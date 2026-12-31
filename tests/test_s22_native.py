"""The native rules answer exactly like the Python ones, on generated cases and on a recorded ledger."""
import json, math, os, random, shutil, subprocess
from pathlib import Path
import pytest
from dte import claude, prices, resources, scheduler

RUST = Path(__file__).resolve().parents[1] / "rust"
pytestmark = pytest.mark.skipif(not shutil.which("cargo"), reason="needs the Rust toolchain")


@pytest.fixture(scope="module")
def binary():
    subprocess.run(["cargo", "build", "-q", "--offline", "--release", "-p", "dte-core", "--example", "decide"], cwd=RUST, check=True)
    return Path(os.environ.get("CARGO_TARGET_DIR", RUST / "target")) / "release/examples/decide"


def ask(binary, questions):
    out = subprocess.run([binary], input="".join(json.dumps(q) + "\n" for q in questions), capture_output=True, text=True, check=True)
    return [json.loads(line) for line in out.stdout.splitlines()]


GLOBS = ["src/*.rs", "src/a.rs", "*", "docs/**", "docs/[ab].md", "docs/a.md", "a?c", "abc", "[", "[]x]", "é*", "", "**/x", "src/[!a].rs"]


def ledger(rng):
    ids = [f"T{n}" for n in range(rng.randint(0, 9))]
    state = lambda: rng.choice(["PENDING", "PENDING", "PENDING", "RUNNING", "DONE", "CANCELLED"])
    return {i: {"task": state(), "delivery": rng.choice(["NONE", "SUBMITTED", "VERIFIED"]), "priority": rng.randint(-1, 2),
                "deps": rng.sample([*ids, "ghost"], rng.choice([0, 0, 1, 1, 2]) if len(ids) > 1 else 0),
                "scope": rng.sample(GLOBS, rng.randint(1, 2))} for i in ids}


def test_scheduler(binary):
    rng = random.Random(22)
    cases = [ledger(rng) for _ in range(4000)]
    said = ask(binary, [{"rule": "ready", "tasks": c} for c in cases])
    for c, (chosen, blocked) in zip(cases, said, strict=True):
        assert (chosen, blocked) == scheduler.ready(c), c
    assert sum(bool(c) for c, _ in said) > 1000 and sum("cycle" in str(b) for _, b in said) > 50      # not vacuous


def test_glob_overlap(binary):
    rng = random.Random(23)
    word = lambda: "".join(rng.choice("ab*?[]!/é") for _ in range(rng.randint(0, 7)))
    pairs = [(a, b) for a in GLOBS for b in GLOBS] + [(word(), word()) for _ in range(20000)]
    said = ask(binary, [{"rule": "overlap", "a": a, "b": b} for a, b in pairs])
    assert [p for p, s in zip(pairs, said, strict=True) if s != scheduler.overlap(*p)] == []
    assert 500 < sum(said) < len(said) - 500


def test_admission(binary):
    rng = random.Random(24)
    cases = [dict(running=rng.randint(0, 6), maximum=rng.randint(1, 6), available=rng.choice([None, rng.randint(1500, 4500)]),
                  psi=rng.choice([None, 0.0, 10.0, 10.5, 20.0, 20.5, round(rng.uniform(0, 40), 2)]),
                  load=rng.choice([None, 1.2, 1.25, 1.5, 1.55, rng.uniform(0, 3)]), spare=rng.choice([0, 600]),
                  tight=rng.random() < .5) for _ in range(20000)]
    said = ask(binary, [{"rule": "admit", **c} for c in cases])
    for c, s in zip(cases, said, strict=True):
        assert tuple(s) == resources.admit(c["running"], c["maximum"], c["available"], c["psi"], load=c["load"],
                                           spare=c["spare"], tight=c["tight"]), c


def test_prices(binary):
    rng = random.Random(25)
    models = [f"claude-{m}" for m in prices.PRICES] + ["claude-haiku-5-5-20261001", "unheard-of", ""]
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "ephemeral_5m_input_tokens", "cache_read_input_tokens")
    cases = [(m, {k: rng.choice([0, rng.randint(0, 150_000)]) for k in keys}) for m in models for _ in range(200)]
    for (m, used), s in zip(cases, ask(binary, [{"rule": "cost", "model": m, "used": u} for m, u in cases]), strict=True):
        assert math.isclose(s, prices.cost(m, used), rel_tol=1e-12, abs_tol=1e-15), (m, used)


def test_a_recorded_project_reads_the_same(binary, tmp_path):
    """Token figures of a transcript with repeated, torn and synthetic lines, against the adapter the controller uses."""
    home = tmp_path / "agent-home/T1/claude/projects/p"
    home.mkdir(parents=True)
    use = lambda mid, out, model="claude-haiku-5-5": json.dumps({"type": "assistant", "message": {"id": mid, "model": model, "content": [], "usage": {
        "input_tokens": 3, "output_tokens": out, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 100}}})
    (home / "s-1.jsonl").write_text("\n".join([use("a", 1), use("a", 9), "torn {", use("b", 5), use("c", 7, "<synthetic>"), '{"type":"user"}']) + "\n")
    (tmp_path / "state.json").write_text(json.dumps({"tasks": {"T1": {
        "task": "DONE", "delivery": "INTEGRATED", "scope": ["a"], "deps": [], "session": "s-1", "executions": [{"provider": "claude", "session": "s-1"}]}}}))
    out = json.loads(subprocess.run([binary, "state", tmp_path], capture_output=True, text=True, check=True).stdout)
    known = claude.Claude("haiku", tmp_path).usage("s-1")
    assert out["sessions"] == {"s-1": [known[k] for k in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")]}
    assert out["progress"] == [1, 1]
