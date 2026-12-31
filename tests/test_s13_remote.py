"""S13: one check on another machine. ssh is SIMULATED (tests/fakes/ssh runs the remote side here) except in the last
section, which uses a REAL throwaway sshd on 127.0.0.1. Bubblewrap is REAL. No real server is qualified by this."""
import ast, getpass, json, os, shutil, signal, socket, subprocess, sys, time
from pathlib import Path

import pytest

from dte import guard, policy, remote
from dte.project import Project
from dte.records import Records
from test_core import git, make_repo

ROOT, FAKES = Path(__file__).resolve().parents[1], Path(__file__).parent / "fakes"
confines = pytest.mark.skipif(not guard.available(), reason="bubblewrap cannot confine here")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    for name in ("ssh/remote-tmp", "ssh/home", "ssh/bin", "path"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "path/ssh").symlink_to(FAKES / "ssh")
    monkeypatch.setenv("PATH", f"{tmp_path / 'path'}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SSH_DIR", str(tmp_path / "ssh"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    for name in ("DTE_UNIT", "DTE_SSH_CONFIG", "FAKE_SSH"):
        monkeypatch.delenv(name, raising=False)
    p = Project.init(make_repo(tmp_path / "repo"))
    policy.trust(p.state, p.repo)
    remote.add(p, "box", "me@box.tailnet.ts.net", 2222)
    log = lambda: [json.loads(x) for x in (tmp_path / "ssh/ssh.log").read_text().splitlines()]
    return dict(p=p, repo=p.repo, tmp=tmp_path / "ssh/remote-tmp", base=tmp_path / "ssh", log=log,
                mode=lambda m: monkeypatch.setenv("FAKE_SSH", m))


def cli(lab, *args, **extra):
    return subprocess.run([sys.executable, "-m", "dte", "remote", *args], cwd=lab["repo"], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(ROOT), **extra}, timeout=60)


def gone(directory, seconds=15):
    end = time.monotonic() + seconds
    while (left := list(directory.glob("dte-remote-*"))) and time.monotonic() < end:
        time.sleep(0.05)
    return not left


def tools(lab, *names):
    for name in names:
        (lab["base"] / "bin" / name).symlink_to(shutil.which(name))
    lab["mode"]("bare")


# ---- the list
@pytest.mark.parametrize("good", ["box", "me@box", "box.tail1234.ts.net", "me@100.101.102.103", "me@fd7a:115c:a1e0::1"])
def test_destinations_ssh_understands_are_accepted(good):
    remote.valid(good, 22)


@pytest.mark.parametrize("bad", ["", "-oProxyCommand=x", "me@-box", "-l@box", "a b", "a;b", "a\nb", "box\n", "$(id)", "a`b`",
                                 "ssh://box", "box:22", "me@", "@box", "a@b@c", "box/x", "fe80::1%eth0", "é"])
def test_anything_else_is_refused(lab, bad):
    with pytest.raises(ValueError):
        remote.add(lab["p"], "other", bad)
    assert list(remote.load(lab["p"])) == ["box"]


def test_ports_and_names_are_checked_and_the_file_is_not_believed(lab):
    for port in (0, 65536, -1, "22", True):
        with pytest.raises(ValueError, match="port"):
            remote.valid("box", port)
    for name in ("", "-x", "a/b", "../x", "a b", "box"):
        with pytest.raises(ValueError):
            remote.add(lab["p"], name, "host")
    (lab["p"].state / "remotes.json").write_text(json.dumps({"box": {"destination": "-oProxyCommand=x", "port": None}}))
    with pytest.raises(ValueError, match="destination"):
        remote.execute(lab["p"], "box", "true")
    assert not (lab["base"] / "ssh.log").exists()


def test_add_list_remove_and_what_add_says(lab):
    out = cli(lab, "add", "two", "host2")
    assert out.returncode == 0 and "sends ALL committed files" in out.stdout
    assert cli(lab, "list").stdout.split("\n")[:2] == [f"{'box':16} me@box.tailnet.ts.net port 2222", f"{'two':16} host2"]
    assert cli(lab, "remove", "two").returncode == 0 and cli(lab, "remove", "two").returncode == 1


def test_only_the_operator_and_only_a_trusted_project(lab):
    for unit in ("w-T1", "pe", "cto"):
        for args in (["list"], ["add", "x", "y"], ["check", "box"], ["exec", "box", "true"]):
            out = cli(lab, *args, DTE_UNIT=unit)
            assert out.returncode == 1 and "operator" in out.stderr
    policy.trust(lab["p"].state, lab["repo"], revoke=True)
    out = cli(lab, "exec", "box", "true")
    assert out.returncode == 1 and "dte trust" in out.stderr and not (lab["base"] / "ssh.log").exists()


# ---- the connection
def test_ssh_is_asked_for_nothing_it_should_not_do(lab, monkeypatch):
    lab["mode"]("unreachable")
    remote.check(lab["p"], "box")
    remote.execute(lab["p"], "box", "echo '; $(reboot)'")
    probe, run = lab["log"]()
    options = {run[i + 1] for i, a in enumerate(run) if a == "-o"}
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no", "ForwardX11=no", "ClearAllForwardings=yes",
            "ControlPath=none", "UpdateHostKeys=no", "ServerAliveInterval=15", "ConnectTimeout=10"} <= options
    assert run[-5:] == ["-p", "2222", "--", "me@box.tailnet.ts.net", remote.BOOT] and probe == run     # never the command
    assert "-F" not in run
    monkeypatch.setenv("DTE_SSH_CONFIG", "/x/config")
    assert remote.argv(remote.get(lab["p"], "box"))[1:3] == ["-F", "/x/config"]


@pytest.mark.parametrize("mode,state", [("unreachable", "UNREACHABLE"), ("auth", "AUTH"), ("unknown", "HOST_KEY_UNKNOWN"),
                                        ("changed", "HOST_KEY_CHANGED")])
def test_a_connection_that_fails_is_named_and_never_judges_the_code(lab, mode, state):
    lab["mode"](mode)
    assert remote.check(lab["p"], "box")[0] == state
    record, _ = remote.execute(lab["p"], "box", "false")
    assert record["state"] == "BLOCKED" and record["why"].startswith(state) and record["exit"] is None
    assert cli(lab, "exec", "box", "true").returncode == 3 and cli(lab, "check", "box").returncode == 1


def test_no_ssh_at_all_is_a_state_too(lab, monkeypatch):
    monkeypatch.setattr(remote, "argv", lambda r: ["/nonexistent/ssh"])
    assert remote.check(lab["p"], "box")[0] == "UNREACHABLE"


@confines
def test_a_ready_machine_and_what_it_has(lab):
    state, facts, _ = remote.check(lab["p"], "box")
    assert state == "READY" and facts["cpus"] > 0 and facts["memory_mib"] > 0 and facts["cleaned"]
    assert all(facts["tools"][t] for t in ("python3", "git", "bwrap", "tar"))
    out = cli(lab, "check", "box").stdout
    assert "box: READY" in out and "bubblewrap" in out and gone(lab["tmp"], 0)


def test_missing_tools_block_and_nothing_runs_unconfined(lab):
    tools(lab)
    assert remote.check(lab["p"], "box")[0] == "MISSING_TOOLS"                       # not even python3
    tools(lab, "python3", "tar", "sh", "touch")
    state, facts, detail = remote.check(lab["p"], "box")
    assert (state, detail) == ("MISSING_TOOLS", "bwrap") and facts["tools"]["git"] is None
    record, _ = remote.execute(lab["p"], "box", f"touch {lab['base']}/escaped")
    assert record["state"] == "BLOCKED" and "bwrap" in record["why"] and record["cleaned"]
    assert not (lab["base"] / "escaped").exists()


def test_a_bubblewrap_that_cannot_confine_blocks(lab):
    tools(lab, "python3", "tar", "sh", "touch")
    broken = lab["base"] / "bin/bwrap"
    broken.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo bubblewrap 1 && exit 0\necho setting up uid map: denied\nexit 1\n")
    broken.chmod(0o755)
    state, _, detail = remote.check(lab["p"], "box")
    assert state == "NO_CONFINEMENT" and "denied" in detail
    record, _ = remote.execute(lab["p"], "box", "true")
    assert record["state"] == "BLOCKED" and "denied" in record["why"] and record["cleaned"]


# ---- one command
@confines
def test_pass_and_fail_are_recorded_for_the_commit_and_the_remote(lab):
    sha = git(lab["repo"], "rev-parse", "HEAD")
    record, ref = remote.execute(lab["p"], "box", "cat a.txt; echo oops >&2")
    assert record["state"] == "PASS" and record["sha"] == sha and record["remote"] == "box" and record["cleaned"]
    assert str(lab["repo"]) in record["output"] and "oops" in record["output"]
    assert Records(lab["p"].state).intact(ref)
    kept = json.loads((lab["p"].state / ref).read_text())
    assert kept["kind"] == "remote-exec" and kept["data"] == record
    out = cli(lab, "exec", "box", "echo bad; exit 255")                  # the command's 255 is not ssh's
    assert out.returncode == 1 and "bad" in out.stdout and f"FAIL {sha[:12]} on box: exit 255" in out.stdout
    assert len(list((lab["p"].state / "evidence/remote").glob("*.json"))) == 2 and gone(lab["tmp"], 0)


@confines
def test_a_command_that_could_not_run_is_not_a_failure_of_the_code(lab):
    for command in ("no-such-tool --x", "./a.txt"):
        record, _ = remote.execute(lab["p"], "box", command)
        assert record["state"] == "BLOCKED" and "could not run" in record["why"], record


@confines
def test_only_the_files_of_that_commit_are_sent_and_all_of_them(lab):
    repo = lab["repo"]
    first = git(repo, "rev-parse", "HEAD")
    (repo / "tests").mkdir(); (repo / "tests/t.txt").write_text("t"); (repo / "v.txt").write_text("$Format:%H$")
    (repo / ".gitattributes").write_text("tests export-ignore\nv.txt export-subst\n*.txt filter=evil\n")
    (repo / ".gitignore").write_text("secret.env\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "two")
    git(repo, "config", "filter.evil.smudge", f"touch {lab['base']}/filter-ran; cat")
    (repo / "secret.env").write_text("S"); (repo / "untracked").write_text("U"); (repo / "a.txt").write_text("EDITED")
    record, _ = remote.execute(lab["p"], "box", "find . -type f | sort; cat v.txt a.txt")
    assert record["state"] == "PASS" and "EDITED" not in record["output"] and "$Format:%H$" in record["output"]
    assert record["output"].split("\n")[:5] == ["./.gitattributes", "./.gitignore", "./a.txt", "./tests/t.txt", "./v.txt"]
    assert not (lab["base"] / "filter-ran").exists()
    record, _ = remote.execute(lab["p"], "box", "find . -type f", first)
    assert record["sha"] == first and record["output"] == "./a.txt\n"
    for bad in ("nope", "--all", "HEAD^{tree}", ""):
        with pytest.raises(ValueError):
            remote.execute(lab["p"], "box", "true", bad)


@confines
def test_the_command_reaches_the_sandbox_exactly_and_no_shell_before_it(lab):
    canary = lab["base"] / "pwned"
    text = f"""printf '%s|' "a'b" '$(touch {canary})' '\\'; echo ü; echo "'; touch {canary}; '" """
    record, _ = remote.execute(lab["p"], "box", text)
    assert record["output"] == f"a'b|$(touch {canary})|\\|ü\n'; touch {canary}; '\n" and not canary.exists()
    assert remote.execute(lab["p"], "box", "-x; true")[0]["state"] == "PASS"             # not an option of sh


@confines
def test_the_command_sees_no_home_no_network_and_cannot_write_outside(lab):
    (lab["base"] / "home/key").write_text("FAKE-KEY")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        record, _ = remote.execute(lab["p"], "box", f"cat {lab['base']}/home/key /etc/shadow /etc/ssh/*; ls -A /tmp /home; "
                                   f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {port}), 2)\"; "
                                   f"touch /usr/x {lab['base']}/x; env; ls /proc | grep -c '^[0-9]'")
    assert "FAKE-KEY" not in record["output"] and "refused" in record["output"], record["output"]
    assert "FAKE_SSH_DIR" not in record["output"] and not (lab["base"] / "x").exists()


@confines
def test_a_commit_with_links_out_of_the_tree_writes_nothing_outside(lab):
    os.symlink(lab["base"], lab["repo"] / "out")
    git(lab["repo"], "add", "-A"); git(lab["repo"], "commit", "-qm", "link")
    record, _ = remote.execute(lab["p"], "box", "readlink out; touch out/escaped")
    assert record["state"] == "FAIL" and str(lab["base"]) in record["output"] and not (lab["base"] / "escaped").exists()


@confines
def test_output_is_bounded_and_safe_to_print(lab):
    out = cli(lab, "exec", "box", r"yes 0123456789 | head -c 3000000; printf '\033[31mred\033[0m \033]0;title\007 \r\b \302\233 \342\200\256end'")
    assert out.returncode == 0 and len(out.stdout) < 70_000 and "red " in out.stdout and "of 30000" in out.stdout
    assert not set(out.stdout) & set("\x1b\x07\r\b\x9b\u202e") and "end" in out.stdout


@confines
def test_a_timeout_stops_everything_and_cleans_even_what_was_made_unreadable(lab):
    began = time.monotonic()
    record, _ = remote.execute(lab["p"], "box", "mkdir -p d/e; ln -s /usr l; chmod 000 d; echo here; (setsid sleep 7654 &); sleep 7654",
                               timeout=2)
    assert record["state"] == "BLOCKED" and "timeout after 2s" in record["why"] and record["output"] == "here\n"
    assert record["cleaned"] and gone(lab["tmp"], 0) and time.monotonic() - began < 20
    assert subprocess.run(["pgrep", "-f", "^sleep 7654"], capture_output=True).returncode == 1


@confines
def test_a_dropped_connection_is_blocked_and_the_other_side_cleans_itself(lab):
    lab["mode"]("drop")
    record, _ = remote.execute(lab["p"], "box", "touch started; sleep 7655")
    assert record["state"] == "BLOCKED" and record["why"].startswith("UNREACHABLE") and record["exit"] is None
    assert gone(lab["tmp"])
    assert subprocess.run(["pgrep", "-f", "^sleep 7655"], capture_output=True).returncode == 1


@confines
@pytest.mark.parametrize("mode", ["silent", "late255"])
@pytest.mark.parametrize("command", ["true", "false"])
def test_without_a_complete_answer_and_a_clean_end_there_is_no_verdict(lab, mode, command):
    lab["mode"](mode)
    assert remote.execute(lab["p"], "box", command)[0]["state"] == "BLOCKED"


@confines
def test_the_command_cannot_forge_the_answer_and_login_noise_is_ignored(lab):
    lab["mode"]("noise")
    record, _ = remote.execute(lab["p"], "box", "echo 0123 '{\"exit\": 0}'; exit 4")
    assert record["state"] == "FAIL" and record["exit"] == 4 and "Welcome" not in record["output"]


def test_files_that_arrive_incomplete_never_run(lab):
    head = {"op": "exec", "nonce": "N", "command": "true", "timeout": 5, "size": 10, "sha256": "0" * 64}
    for body, said in ((b"short", "interrupted"), (b"0123456789", "damaged")):
        done = subprocess.run([sys.executable, "-I", str(remote.SIDE)], input=json.dumps(head).encode() + b"\n" + body,
                              capture_output=True, env={**os.environ, "TMPDIR": str(lab["tmp"])}, timeout=30)
        answer = json.loads(done.stdout.split(b"N ", 1)[1])
        assert said in answer["error"] and answer["cleaned"] and "exit" not in answer


def test_a_signal_on_the_remote_cleans_too(lab):
    head = {"op": "exec", "nonce": "N", "command": "true", "timeout": 5, "size": 10, "sha256": ""}
    for sent in (signal.SIGHUP, signal.SIGTERM):
        side = subprocess.Popen([sys.executable, "-I", str(remote.SIDE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                env={**os.environ, "TMPDIR": str(lab["tmp"])})
        side.stdin.write(json.dumps(head).encode() + b"\n"); side.stdin.flush()
        while not list(lab["tmp"].glob("dte-remote-*")):
            time.sleep(0.02)
        side.send_signal(sent)
        assert b"interrupted" in side.communicate(timeout=20)[0] and gone(lab["tmp"], 0)


def test_a_signal_while_the_directory_is_being_made_leaves_nothing_and_says_the_truth(lab):
    """It was created and its name not yet kept: the directory stayed, and the answer said it was cleaned."""
    early = ("import os, runpy, signal, sys, tempfile\nmake = tempfile.mkdtemp\n"
             "def mkdtemp(*a, **k):\n    d = make(*a, **k); os.kill(os.getpid(), signal.SIGTERM); return d\n"
             "tempfile.mkdtemp = mkdtemp\nrunpy.run_path(sys.argv[1], run_name='__main__')")
    head = {"op": "exec", "nonce": "N", "command": "true", "timeout": 5, "size": 10, "sha256": ""}
    done = subprocess.run([sys.executable, "-I", "-c", early, str(remote.SIDE)], input=json.dumps(head).encode() + b"\n", capture_output=True,
                          timeout=20, env={**os.environ, "TMPDIR": str(lab["tmp"])})
    assert b"interrupted" in done.stdout and b'"cleaned": true' in done.stdout and gone(lab["tmp"], 0), done
    assert not done.stderr


def test_the_remote_side_stays_readable_by_an_old_python():
    ast.parse(remote.SIDE.read_text(), feature_version=(3, 6))


# ---- REAL ssh, on this machine only. Not a qualification of a real server.
@pytest.fixture
def sshd(tmp_path, monkeypatch):
    if not Path("/usr/sbin/sshd").exists() or not shutil.which("ssh-keygen"):
        pytest.skip("no /usr/sbin/sshd here: the real ssh path is not exercised")
    if not guard.available():
        pytest.skip("bubblewrap cannot confine here")
    base = tmp_path / "sshd"
    (base / "tmp").mkdir(parents=True); base.chmod(0o700)
    for name in ("host", "user", "stranger"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "throwaway", "-f", str(base / name)], check=True)
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    (base / "authorized").write_text((base / "user.pub").read_text())
    (base / "sshd_config").write_text(
        f"ListenAddress 127.0.0.1\nPort {port}\nHostKey {base}/host\nAuthorizedKeysFile {base}/authorized\nPidFile none\n"
        "StrictModes no\nUsePAM no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitUserRC no\n"
        f"SetEnv TMPDIR={base}/tmp\n")
    (base / "known").write_text(f"[127.0.0.1]:{port} {(base / 'host.pub').read_text()}")

    def client(key="user", known="known"):
        (base / "config").write_text(
            f"Host loop\n HostName 127.0.0.1\n Port {port}\n User {getpass.getuser()}\n IdentityFile {base}/{key}\n"
            f" IdentitiesOnly yes\n IdentityAgent none\n UserKnownHostsFile {base}/{known}\n GlobalKnownHostsFile /dev/null\n")
    client()
    with open(base / "log", "w") as log:
        server = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(base / "sshd_config")], stderr=log)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                if server.poll() is not None:
                    pytest.skip(f"sshd does not start unprivileged: {(base / 'log').read_text()[-300:]}")
                time.sleep(0.05)
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg")); monkeypatch.delenv("DTE_UNIT", raising=False)
        monkeypatch.setenv("DTE_SSH_CONFIG", str(base / "config"))
        p = Project.init(make_repo(tmp_path / "repo"))
        policy.trust(p.state, p.repo); remote.add(p, "loop", "loop")
        yield dict(p=p, repo=p.repo, base=base, tmp=base / "tmp", client=client, server=server)
    finally:
        server.terminate(); server.wait(10)


def test_real_ssh_ready_pass_fail_and_timeout(sshd):
    p = sshd["p"]
    state, facts, detail = remote.check(p, "loop")
    assert state == "READY", (state, detail, (sshd["base"] / "log").read_text()[-1500:])
    (sshd["repo"] / "big.bin").write_bytes(os.urandom(5_000_000))
    git(sshd["repo"], "add", "-A"); git(sshd["repo"], "commit", "-qm", "big")
    record, ref = remote.execute(p, "loop", "wc -c < big.bin; ls -A")
    assert record["state"] == "PASS" and record["output"] == "5000000\na.txt\nbig.bin\n" and Records(p.state).intact(ref)
    record, _ = remote.execute(p, "loop", "exit 255")
    assert record["state"] == "FAIL" and record["exit"] == 255
    record, _ = remote.execute(p, "loop", "sleep 7656", timeout=1)
    assert record["state"] == "BLOCKED" and "timeout" in record["why"] and record["cleaned"] and gone(sshd["tmp"], 0)


def test_real_ssh_refuses_unknown_and_changed_host_keys_and_other_users(sshd):
    p, base = sshd["p"], sshd["base"]
    sshd["client"](known="empty")
    assert remote.check(p, "loop")[0] == "HOST_KEY_UNKNOWN" and not (base / "empty").exists()        # and learnt nothing
    where = (base / "known").read_text().split()[0]
    (base / "other").write_text(f"{where} {(base / 'stranger.pub').read_text()}")
    sshd["client"](known="other")
    assert remote.check(p, "loop")[0] == "HOST_KEY_CHANGED"
    sshd["client"](key="stranger")
    assert remote.check(p, "loop")[0] == "AUTH"
    sshd["client"]()
    sshd["server"].terminate(); sshd["server"].wait(10)
    assert remote.check(p, "loop")[0] == "UNREACHABLE"


def test_real_ssh_connection_lost_in_the_middle_leaves_nothing(sshd):
    run = subprocess.Popen([sys.executable, "-m", "dte", "remote", "exec", "loop", "touch started; sleep 7657"], text=True,
                           cwd=sshd["repo"], env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.PIPE)
    end = time.monotonic() + 20
    while not list(sshd["tmp"].glob("dte-remote-*/tree/started")) and time.monotonic() < end:
        time.sleep(0.05)
    client = Path(f"/proc/{run.pid}/task/{run.pid}/children").read_text().split()
    assert len(client) == 1 and Path(f"/proc/{client[0]}/comm").read_text() == "ssh\n"
    os.kill(int(client[0]), signal.SIGKILL)
    out, _ = run.communicate(timeout=30)
    assert run.returncode == 3 and "BLOCKED" in out and gone(sshd["tmp"])
    assert subprocess.run(["pgrep", "-f", "^sleep 7657"], capture_output=True).returncode == 1
