"""Project quality profiles: which commands of the repository's own tools decide. Only what was qualified on a real
toolchain is built in; anything else is a JSON file the operator writes. Kept in the state directory, out of the
workers' reach, and frozen into each task when it is registered."""
import json, re, shutil
from fnmatch import fnmatchcase
from pathlib import Path

CARGO_JUNIT, JUNIT_RUN = (Path(__file__).with_name(name) for name in ("cargo_junit.py", "junit_run.py"))
# the project's own build when it has one; otherwise every source has to parse
NODE_BUILD = ("""if [ -f package.json ]; then node -e 'JSON.parse(fs.readFileSync("package.json"))' || exit 1; fi; """
              """if [ -f package.json ] && node -e 'process.exit((JSON.parse(fs.readFileSync("package.json")).scripts || {}).build ? 0 : 1)'; then npm run build; """
              """else find . -name node_modules -prune -o -type f \\( -name '*.js' -o -name '*.mjs' -o -name '*.cjs' \\) -print0 | xargs -0 -r -n1 node --check; fi""")
BUILTIN = {
    "python": {"name": "python", "test": 'python3 -m pytest -q -p no:cacheprovider --junitxml="$DTE_REPORT"',
               "tests": ["tests/*.py", "*/tests/*.py", "test_*.py", "*/test_*.py", "*_test.py"],
               "checks": [{"id": "syntax", "run": "python3 -c \"import ast, pathlib; [ast.parse(p.read_bytes(), str(p)) "
                                                  "for p in pathlib.Path('.').rglob('*.py')]\""}]},
    # integration tests (tests/) only: tests inside src/ cannot be separated from the code for the RED run
    "rust": {"name": "rust", "test": 'python3 "$DTE_CRITERIA/cargo_junit.py" cargo test --offline',
             "tests": ["tests/*.rs"], "checks": [{"id": "build", "run": "cargo build --offline -q"}],
             "files": [str(CARGO_JUNIT)]},
    # the runners these toolchains bring themselves: nothing is installed. Packages from a registry are not reachable in the sandbox
    "node": {"name": "node", "test": 'python3 "$DTE_CRITERIA/junit_run.py" node node --test',
             "tests": ["*.test.js", "*.test.mjs", "*.test.cjs", "*.test.ts", "test/*.js", "test/*.mjs", "test/*.cjs", "test/*.ts"],
             "checks": [{"id": "build", "run": NODE_BUILD}], "files": [str(JUNIT_RUN)]},
    "go": {"name": "go", "test": 'python3 "$DTE_CRITERIA/junit_run.py" go go test -json ./...',
           "tests": ["*_test.go"], "checks": [{"id": "vet", "run": "GOTOOLCHAIN=local go vet ./..."}],
           "files": [str(JUNIT_RUN)]},
}
# what a project of that language cannot be built or tested without: its absence means that the project is still to be created
MARKER = {"rust": "Cargo.toml", "go": "go.mod"}
TOOL = {"python": "python3", "rust": "cargo", "node": "node", "go": "go"}
IGNORE = {"python": "__pycache__/\n*.pyc\n.venv/\n", "rust": "/target/\n", "node": "node_modules/\n", "go": "/bin/\n"}
SIGNS = (("rust", ("Cargo.toml",), ()), ("go", ("go.mod",), (".go",)), ("node", ("package.json",), (".js", ".mjs", ".ts")),
         ("python", ("pyproject.toml", "setup.py"), (".py",)))


def detect(files):
    """The built-in profile these committed files call for, or "". A file that names the project wins over loose sources."""
    top = set(files)
    return next((n for n, names, _ in SIGNS if top & set(names)),
                next((n for n, _, ends in SIGNS if ends and any(f.endswith(ends) for f in files)), ""))


def untested(profile, files):
    """Does no committed file look like a test of this profile?"""
    return not any(fnmatchcase(f, g) for f in files for g in profile.get("tests", []))


CODE = r"(py|[cm]?[jt]sx?|rs|go|rb|java|kt|php|cs|exs?|swift|c|cc|cpp)"
LIKE_TESTS = re.compile(rf"(^|/)(__tests__|tests?|specs?)/(.*/)?[^/]+\.{CODE}$|[._](spec|test)\.{CODE}$|(^|/)test_[^/]+\.{CODE}$")


def unclaimed(profile, files, package=""):
    """Tests this project seems to have and this profile would never run, in words, or ""."""
    if found := [f for f in files if LIKE_TESTS.search(f) and "node_modules/" not in f and not any(fnmatchcase(f, g) for g in profile.get("tests", []))]:
        return f"this project seems to have tests ({', '.join(found[:3])}{', ...' if len(found) > 3 else ''})"
    try:
        said = json.loads(package or "{}").get("scripts", {}).get("test", "")
    except (ValueError, AttributeError):
        return ""
    if profile["name"] == "node" and isinstance(said, str) and said and "no test specified" not in said and "node --test" not in said:
        return f"package.json has tests of its own (`{said[:80]}`)"
    return ""


def started(profile, files):
    """Is there something here that the toolchain can already build?"""
    return profile["name"] not in MARKER or MARKER[profile["name"]] in files


def missing_tool(name):
    """Why this profile cannot run on this computer, or ""."""
    tool = TOOL.get(name)
    return f"{tool} is not installed" if tool and not shutil.which(tool) else ""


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
