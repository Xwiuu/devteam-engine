"""Telemetry and admission. Controller tests use the SIMULATED runtime of test_controller."""
import os, subprocess, sys, time
from dte import procs, resources, telemetry
from test_controller import add, deliver, env, task, workers  # noqa: F401 (fixture)


def test_admission_refuses_cpu_overload_and_keeps_room_for_a_reviewer():
    ok = lambda **kw: resources.admit(0, 3, 8000, 0.0, **kw)
    assert ok(load=0.5)[0]
    assert "cpu" in ok(load=2.0)[1]
    assert not resources.admit(0, 3, 2700, 0.0, spare=resources.PER_WORKER_MIB)[0]     # worker: reviewer must fit
    assert resources.admit(0, 1, 2700, 0.0)[0]                                        # the reviewer itself does


def test_after_a_refusal_admission_reopens_only_with_margin():
    assert resources.admit(0, 3, 8000, 15.0)[0] and not resources.admit(0, 3, 8000, 15.0, tight=True)[0]
    assert resources.admit(0, 3, 8000, 0.0, load=1.3)[0] and not resources.admit(0, 3, 8000, 0.0, load=1.3, tight=True)[0]
    assert resources.admit(0, 3, 2700, 0.0)[0] and not resources.admit(0, 3, 2700, 0.0, tight=True)[0]


def test_workers_started_in_one_pass_are_counted_before_they_use_memory(env):
    env["free"][0] = 2048 + 600 + 600 * 2 + 10            # reserve + reviewer + two workers
    for t in ("T1", "T2", "T3"):
        add(env, t)
    env["ctl"].tick()
    assert sorted(workers(env)) == ["w-T1", "w-T2"] and "memory low" in env["s"].load()["admission"]


def test_cpu_load_blocks_new_workers_but_not_the_review(env):
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1")
    add(env, "T2")
    ctl = env["make"](cpu=lambda: 3.0)
    ctl.tick()
    assert task(env, "T1")["task"] == "DONE" and task(env, "T2")["task"] == "PENDING"
    assert "cpu" in env["s"].load()["admission"]


def test_admission_does_not_flap_around_the_threshold(env):
    load = [2.0]
    add(env, "T1"); ctl = env["make"](cpu=lambda: load[0]); ctl.tick()
    load[0] = 1.3; ctl.tick()
    assert workers(env) == []
    load[0] = 0.5; ctl.tick()
    assert workers(env) == ["w-T1"]


def test_telemetry_groups_real_processes_and_reports_used_memory():
    mark = {**os.environ, "DTE_OWNER": "tele-test", "DTE_UNIT": "w-X"}
    child = subprocess.Popen([sys.executable, "-c", "import time; x = bytearray(30_000_000); time.sleep(20)"], env=mark)
    try:
        time.sleep(1.0)
        groups = telemetry.sample("tele-test", "no-such-session", controller=os.getpid())["groups"]
        assert groups["agents"]["processes"] == 1 and 25 <= groups["agents"]["mib"] < 200
        assert groups["controller"]["processes"] == 1 and groups["herdr"]["processes"] == 0
        assert groups["review"]["processes"] == 0 == groups["verify"]["processes"]
    finally:
        child.kill(); child.wait()


def test_host_reading_has_memory_swap_pressure_and_load():
    host = telemetry.host()
    assert host["available_mib"] > 0 and host["swap_total_mib"] >= host["swap_used_mib"] >= 0
    assert host["load_per_cpu"] >= 0 and host["cpus"] >= 1 and "pressure" in host


from test_failover import fail, launches, multi, start  # noqa: E402,F401 (fixture)


def test_failover_without_memory_for_a_reviewer_keeps_the_work_and_says_so(multi):
    start(multi)
    multi["free"][0] = 2700
    fail(multi, "T1", "QUOTA_EXHAUSTED"); multi["ctl"].tick()
    t = task(multi, "T1")
    assert t["provider"] == "claude" and "not replaced: memory low" in t["attention"] and len(launches(multi)) == 1
    assert (multi["p"].state / "worktrees/T1/T1-half.txt").exists()
    multi["free"][0] = 32000; multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "kilo"


def test_a_confined_agent_is_the_agent_and_one_worker(monkeypatch):
    def proc(pid, ppid, argv):
        return procs.Proc(pid, ppid, 1, argv, "/", "p", "w-T1")
    table = {1: proc(10, 1, ["bwrap", "--"]), 2: proc(11, 10, ["bwrap", "--"]), 3: proc(12, 11, ["claude"]),
             4: proc(13, 12, ["pytest"])}
    monkeypatch.setattr(telemetry.procs, "snapshot", lambda: procs.Snapshot({p.pid: p for p in table.values()}))
    monkeypatch.setattr(telemetry, "_used", lambda pid: (10.0, 1.0))
    seen = telemetry.sample("p", "s")
    assert seen["workers"] == 1
    assert seen["groups"]["agents"]["processes"] == 3 and seen["groups"]["children"]["processes"] == 1
