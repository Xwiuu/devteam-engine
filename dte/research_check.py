"""Checks the findings of one research line. Standalone: frozen with the task's criteria, run by the controller inside
the check sandbox as `python3 -I`, from the repository root. Findings are data written by a model: nothing here is
believed. `evidence` never runs what they name; `experiments` does, in a throwaway copy, and its exit code is the
verdict."""
import ctypes, json, os, re, shutil, signal, stat, subprocess, sys, tempfile
from pathlib import Path, PurePosixPath

CONFIDENCE = ("high", "medium", "low")
EVIDENCE = {"file": ({"path", "quote"}, set()), "experiment": ({"run"}, {"exit", "stdout"}), "source": ({"ref"}, set())}
MAX_CLAIMS, MAX_EVIDENCE, MAX_BYTES, MAX_FILES, MAX_LINE_BYTES = 10, 5, 64 * 1024, 50, 1 << 20
MAX_READ, EXPERIMENT_S = 4 << 20, 120
COLLECTED = re.compile(r"test_.*|.*_test\..*|conftest\.py")    # the project's own test run would pick these up


def need(ok, why):
    if not ok:
        raise ValueError(f"findings: {why}")


def _text(value, limit, what, one_line=True):
    need(isinstance(value, str) and value.strip() and len(value) <= limit, f"{what} is a text of up to {limit} characters")
    need(not one_line or value.isprintable(), f"{what} is one line without control characters")


def validate(data):
    """The findings as given, or ValueError. Every field is known and bounded."""
    need(isinstance(data, dict) and set(data) == {"claims"}, 'the document is {"claims": [...]}')
    claims, seen = data["claims"], set()
    need(isinstance(claims, list) and 0 < len(claims) <= MAX_CLAIMS, f"claims is a list of 1 to {MAX_CLAIMS}")
    for c in claims:
        need(isinstance(c, dict) and set(c) == {"id", "claim", "confidence", "evidence"},
             "claim fields are id, claim, confidence, evidence")
        need(isinstance(c["id"], str) and re.fullmatch(r"[A-Za-z0-9]{1,12}", c["id"]),
             "a claim id is up to 12 letters or digits")
        need(c["id"] not in seen, f"claim {c['id']} is listed twice")
        seen.add(c["id"])
        _text(c["claim"], 400, f"{c['id']}: claim")
        need(c["confidence"] in CONFIDENCE, f"{c['id']}: confidence is one of {', '.join(CONFIDENCE)}")
        need(isinstance(c["evidence"], list) and 0 < len(c["evidence"]) <= MAX_EVIDENCE,
             f"{c['id']}: evidence is a list of 1 to {MAX_EVIDENCE}")
        for e in c["evidence"]:
            _evidence(c["id"], e)
    return data


def _evidence(cid, e):
    need(isinstance(e, dict) and isinstance(e.get("kind"), str) and e["kind"] in EVIDENCE,
         f"{cid}: evidence kind is one of {', '.join(EVIDENCE)}")
    required, optional = EVIDENCE[e["kind"]]
    need(required <= set(e) - {"kind"} <= required | optional,
         f"{cid}: {e['kind']} evidence has {sorted(required)}, optionally {sorted(optional)}")
    if e["kind"] == "file":
        _text(e["path"], 300, f"{cid}: path")
        _text(e["quote"], 2000, f"{cid}: quote", one_line=False)
        path = PurePosixPath(e["path"])
        need(not path.is_absolute() and not {"..", ".git"} & set(path.parts), f"{cid}: path must stay inside the repository")
        need(not re.match(r"research/M\d+(/|$)", str(path)), f"{cid}: findings are not evidence for findings")
    elif e["kind"] == "source":
        _text(e["ref"], 500, f"{cid}: ref")
    else:
        _text(e["run"], 2000, f"{cid}: run", one_line=False)
        need(type(e.get("exit", 0)) is int, f"{cid}: exit is a number")
        need(isinstance(e.get("stdout", ""), str) and len(e.get("stdout", "")) <= 2000,
             f"{cid}: stdout is a text of up to 2000 characters")


def _read(path, limit, what):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and info.st_size <= limit, f"{what} is a regular file of up to {limit} bytes")
    return path.read_bytes()


def load(root, line):
    """Findings of the line's directory, which may hold only a few small regular files."""
    need((root / line).resolve() == root / line, f"{line} is reached through a link")
    files = [f for f in (root / line).rglob("*") if f.is_symlink() or not f.is_dir()]
    need(len(files) <= MAX_FILES, f"a line delivers at most {MAX_FILES} files")
    total = 0
    for f in files:
        name = f.relative_to(root)
        need(stat.S_ISREG(f.lstat().st_mode), f"{name} is a link or special file")
        need(not COLLECTED.fullmatch(f.name), f"{name} would be collected as a project test: rename it")
        total += f.lstat().st_size
    need(total <= MAX_LINE_BYTES, f"a line delivers at most {MAX_LINE_BYTES} bytes")
    need((root / line / "findings.json") in files, f"{line}/findings.json was not delivered")
    return validate(json.loads(_read(root / line / "findings.json", MAX_BYTES, "findings.json").decode()))


def quoted(root, claims):
    """What is wrong with the file evidence: [] when every quote is where it is said to be."""
    bad = []
    for c in claims:
        for e in (e for e in c["evidence"] if e["kind"] == "file"):
            path = root / e["path"]
            try:
                need(path.resolve() == path, "reached through a link")
                if e["quote"] not in _read(path, MAX_READ, "it").decode(errors="replace"):
                    bad.append(f"{c['id']}: the quote is not in {e['path']}")
            except (OSError, ValueError) as why:
                bad.append(f"{c['id']}: {e['path']} cannot be used: {why}")
    return bad


def reproduce(root, e):
    """Why this experiment does not give what was claimed, or ""."""
    env = {k: v for k, v in os.environ.items() if k not in ("DTE_CRITERIA", "DTE_REPORT")}
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as out:
        tree = Path(tmp) / "tree"                       # each one starts from the commit, whatever the others did
        shutil.copytree(root, tree, symlinks=True)
        child = subprocess.Popen(["sh", "-c", e["run"]], cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            code = child.wait(EXPERIMENT_S)
        except subprocess.TimeoutExpired:
            code = None
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
        out.seek(0)
        got = out.read(1 << 16).decode(errors="replace").strip()
    if code != e.get("exit", 0):
        return f"{'timeout' if code is None else f'exit {code}'}, expected exit {e.get('exit', 0)}"
    if "stdout" in e and got != e["stdout"].strip():
        return f"stdout {got[:200]!r}, expected {e['stdout'].strip()[:200]!r}"
    return ""


def main(phase, line):
    # same user, same namespace: without this an experiment could write this process's memory or descriptors
    if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0):           # PR_SET_DUMPABLE
        raise OSError("cannot protect the verifier")
    root = Path.cwd().resolve()
    claims = load(root, line)["claims"]
    if phase == "evidence":
        if bad := quoted(root, claims):
            raise ValueError("; ".join(bad))
        cases = "".join(f'<testcase classname="findings" name="{c["id"]}"/>' for c in claims)
        Path(os.environ["DTE_REPORT"]).write_text(
            f'<testsuite tests="{len(claims)}" failures="0" errors="0" skipped="0">{cases}</testsuite>')
    elif phase == "experiments":
        for c in claims:
            for e in (e for e in c["evidence"] if e["kind"] == "experiment"):
                if why := reproduce(root, e):
                    raise ValueError(f"{c['id']}: `{e['run'][:80]}` does not reproduce: {why}")
    else:
        raise ValueError(f"unknown phase {phase}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, RecursionError, shutil.Error) as error:
        print(str(error)[:600])
        sys.exit(1)
