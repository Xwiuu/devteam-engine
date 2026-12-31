"""Project quality profiles: which commands of the repository's own tools decide. Only what was qualified on a real
toolchain is built in; anything else is a JSON file the operator writes. Kept in the state directory, out of the
workers' reach, and frozen into each task when it is registered."""
import json
from pathlib import Path

CARGO_JUNIT = Path(__file__).with_name("cargo_junit.py")
BUILTIN = {
    "python": {"name": "python", "test": 'python3 -m pytest -q -p no:cacheprovider --junitxml="$DTE_REPORT"',
               "tests": ["tests/*.py", "*/tests/*.py", "test_*.py", "*/test_*.py", "*_test.py"],
               "checks": [{"id": "syntax", "run": "python3 -c \"import ast, pathlib; [ast.parse(p.read_bytes(), str(p)) "
                                                  "for p in pathlib.Path('.').rglob('*.py')]\""}]},
    # integration tests (tests/) only: tests inside src/ cannot be separated from the code for the RED run
    "rust": {"name": "rust", "test": 'python3 "$DTE_CRITERIA/cargo_junit.py" cargo test --offline',
             "tests": ["tests/*.rs"], "checks": [{"id": "build", "run": "cargo build --offline -q"}],
             "files": [str(CARGO_JUNIT)]},
}


def builtin(name):
    if name not in BUILTIN:
        raise ValueError(f"built-in profiles are {', '.join(BUILTIN)}; otherwise give a JSON file")
    return BUILTIN[name]


def read(source):
    if source in BUILTIN or not source.endswith(".json"):
        return builtin(source)
    data = json.loads(Path(source).read_text())
    if not (isinstance(data, dict) and data.get("name") and not set(data) - {"name", "test", "tests", "checks"}
            and all(isinstance(c, dict) and c.get("id") and c.get("run") for c in data.get("checks", []))):
        raise ValueError("a profile has a name and optionally test, tests (globs) and checks [{id, run}]")
    return data


def load(state):
    try:
        return json.loads((Path(state) / "profile.json").read_text())
    except FileNotFoundError:
        return None


def save(state, profile):
    path = Path(state) / "profile.json"
    if profile is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps(profile, indent=1))


def apply(profile, accept, objective, contract):
    """(acceptance command, extra frozen files, contract) of a task registered under `profile` (or None)."""
    if not profile:
        return accept, [], contract
    checks = [{"id": f"P-{c['id']}", "text": f"project check: {c['id']}", "check": {"run": c["run"]}}
              for c in profile.get("checks", [])]
    if checks:
        contract = dict(contract or {"objective": objective}, criteria=[*(contract or {}).get("criteria", []), *checks])
    if contract:
        tdd = dict(contract.get("tdd") or {"required": False, "exception": "not asked for by this task's contract"})
        if profile.get("tests"):
            tdd.setdefault("tests", profile["tests"])
            tdd["guard"] = profile["tests"]              # existing tests are protected whatever the contract names
        contract["tdd"] = tdd
    return accept or profile.get("test"), profile.get("files", []), contract
