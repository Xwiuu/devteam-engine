"""What a project is made of, told by its own files, and the real commands that build and test it. Nobody is asked what a file already
says. Reading only: no command of the project runs here. What was tried with the real tools and what only with their documented output
is in docs/guide/quality.md."""
import contextlib, json, os, re, shlex, shutil, subprocess
from fnmatch import fnmatchcase
from pathlib import Path

from . import profiles
from .store import read_regular

DEEPEST, MOST = 4, 8                        # directories below the root where a part may begin; parts looked at
SKIPPED = re.compile(r"(^|/)(node_modules|vendor|target|build|dist|\.venv|venv|\.dart_tool|third_party|fixtures|testdata|examples?)/")
JUNIT = 'python3 "$DTE_CRITERIA/junit_run.py"'
JS_TESTS = [f"*{dot}.{end}" for dot in (".test", ".spec") for end in ("js", "jsx", "mjs", "cjs", "ts", "tsx", "mts", "cts")] + \
    [f"{top}{place}/*.{end}" for place in ("__tests__", "test", "tests") for top in ("", "*/") for end in ("js", "jsx", "mjs", "cjs", "ts", "tsx")]
JVM_TESTS = [f"{top}src/{kind}/*" for top in ("", "*/") for kind in ("test", "integrationTest")]
# manifests in the order in which a folder that holds several is understood: the first says what it is for
MANIFESTS = (("flutter", ("pubspec.yaml",)), ("maven", ("pom.xml",)), ("gradle", ("settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts")),
             ("php", ("composer.json", "phpunit.xml", "phpunit.xml.dist")), ("rust", ("Cargo.toml",)), ("go", ("go.mod",)),
             ("python", ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "pytest.ini")), ("node", ("package.json",)))
NAMES = {"python": "Python", "node": "JavaScript/TypeScript", "go": "Go", "rust": "Rust", "maven": "Java (Maven)", "gradle": "Java/Kotlin (Gradle)",
         "php": "PHP", "dart": "Dart", "flutter": "Flutter"}
LOOSE = {"python": (".py",), "node": (".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx"), "go": (".go",), "php": (".php",), "maven": (".java",), "rust": (".rs",), "dart": (".dart",)}
# written in a language whose tests DTE cannot run by itself: the owner is the one who knows the command
OTHER = {".rb": "Ruby", ".cs": "C#", ".fs": "F#", ".c": "C", ".cc": "C++", ".cpp": "C++", ".swift": "Swift", ".ex": "Elixir", ".exs": "Elixir", ".scala": "Scala",
         ".hs": "Haskell", ".lua": "Lua", ".pl": "Perl", ".zig": "Zig", ".clj": "Clojure", ".erl": "Erlang", ".jl": "Julia", ".r": "R", ".m": "Objective-C", ".kt": "Kotlin"}
# with a runner of its own the sources may be anything it translates: `node --check` would refuse them
JS_BUILD = ("""node -e 'JSON.parse(fs.readFileSync("package.json"))' && """
            """if node -e 'process.exit((JSON.parse(fs.readFileSync("package.json")).scripts || {}).build ? 0 : 1)'; then npm run build; """
            """elif [ -f tsconfig.json ] && [ -x node_modules/.bin/tsc ]; then node_modules/.bin/tsc --noEmit; fi""")
# what is installed beside the code, outside Git: a check sees it read-only, in the same place
USES = {"node": ("node_modules",), "php": ("vendor",), "python": (".venv", "venv"), "dart": (".dart_tool",), "flutter": (".dart_tool",)}
# a stack the CTO may choose for a project that has nothing yet
NEW = ("python", "node", "go", "rust", "maven", "gradle", "php", "dart", "flutter")


def _text(root, name):
    return (read_regular(Path(root) / name) or b"").decode(errors="replace")


def _prefixed(where, globs):
    return [f"{where}/{g}" for g in globs] if where else list(globs)


def _has_pytest():
    """Does the Python that the sandbox will find have it? One of pyenv or conda is not seen there. Asked away from the project: a file of it
    called pytest.py would run here, outside the sandbox."""
    seen = ("/usr", Path.home() / ".local/bin", Path.home() / ".local/lib")
    own = next((str(f) for d in os.environ.get("PATH", "").split(os.pathsep) if d and (f := Path(d) / "python3").is_file()
                and any(f.resolve().is_relative_to(s) for s in seen)), "/usr/bin/python3")
    try:
        return subprocess.run([own, "-P", "-c", "import pytest"], cwd="/", capture_output=True, timeout=20, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _python(root, where, files):
    base, here = dict(profiles.BUILTIN["python"]), Path(root) / where
    for venv in USES["python"]:
        # looked at and never run: whatever is in the project's folder runs inside the sandbox only
        if (here / venv / "bin/python").exists() and (any((here / venv).glob("lib/python3*/site-packages/pytest/__init__.py")) or (
                re.search(r"^include-system-site-packages\s*=\s*true", _text(here, f"{venv}/pyvenv.cfg"), re.M | re.I) and _has_pytest())):
            return {**base, "test": base["test"].replace("python3 -m pytest", f"{venv}/bin/python -m pytest", 1), "uses": [venv]}
    return {**base, "missing": "" if _has_pytest() else "pytest is not installed: install the package `python3-pytest`, or run `pip install pytest` in the project's .venv"}


def _script(root, where):
    """(the runner that `npm test` names, its arguments). Arguments are kept only from a command that is nothing but the runner."""
    with contextlib.suppress(ValueError, AttributeError, TypeError, RecursionError):
        package = json.loads(_text(root, f"{where}/package.json" if where else "package.json") or "{}")
        said = (package.get("scripts") or {}).get("test") or ""
        known = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
        for name in ("vitest", "jest", "mocha", "node --test"):
            if re.search(rf"(^|[\s/]){re.escape(name)}(\s|$)", said):
                words = shlex.split(said) if not re.search(r"[|&;<>$`]", said) else []
                at = len(name.split())
                args = words[at:] if words[:at] == name.split() else []
                return name, [a for a in args if a not in ("run", "--watch", "--watchAll", "--coverage")]
        if said and "no test specified" not in said:
            return said, None
        for name in ("vitest", "jest", "mocha"):
            if name in known:
                return name, []
    return "", []


def _node(root, where, files):
    runner, args = _script(root, where)
    base = dict(profiles.BUILTIN["node"])
    if args is None:
        return {**base, "unknown": f"`npm test` runs `{runner[:80]}`, whose results DTE cannot read by itself"}
    given = " ".join(map(shlex.quote, args))
    bin_, command = "node_modules/.bin/", {
        "vitest": 'vitest run --reporter=default --reporter=junit --outputFile.junit="$DTE_REPORT"',
        "jest": "", "mocha": 'mocha --reporter xunit --reporter-option output="$DTE_REPORT"'}
    if runner not in command:
        return {**base, "uses": ["node_modules"], "missing": profiles.missing_tool("node")}
    test = f"{JUNIT} jest {bin_}jest {given}".strip() if runner == "jest" else f"{bin_}{command[runner]} {given}".strip()
    return {**base, "test": test, "tests": JS_TESTS, "uses": ["node_modules"], "checks": [{"id": "build", "run": JS_BUILD}],
            "missing": "" if (Path(root) / where / bin_ / runner).exists() else f"{runner} is not there: run `npm install` in {where or 'the project'}"}


def _maven(root, where, files):
    own = f"{where}/mvnw" if where else "mvnw"
    mvn = "sh ./mvnw" if own in files else "mvn"
    lacks = "" if own in files or shutil.which("mvn") else "Maven is not installed: install the package `maven`"
    return {"test": f"{JUNIT} files '**/target/surefire-reports/TEST-*.xml' {mvn} -o -q -B test", "tests": JVM_TESTS, "tools": ["mvn"],
            "checks": [{"id": "build", "run": f"{mvn} -o -q -B test-compile"}], "missing": lacks if shutil.which("javac") else "a JDK is not installed: install the package `java-latest-openjdk-devel` or `default-jdk`"}


def _gradle(root, where, files):
    own = f"{where}/gradlew" if where else "gradlew"
    gradle = "sh ./gradlew" if own in files else "gradle"
    lacks = "" if own in files or shutil.which("gradle") else "Gradle is not installed: install it, or add the Gradle wrapper to the project"
    gradle = f"GRADLE_RO_DEP_CACHE=/dte-gradle {gradle} --offline --no-daemon -q"
    return {"test": f"{JUNIT} files '**/build/test-results/*/TEST-*.xml' env {gradle} test", "tests": JVM_TESTS, "tools": ["gradle"],
            "checks": [{"id": "build", "run": f"{gradle} testClasses"}], "missing": lacks if shutil.which("javac") else "a JDK is not installed: install the package `java-latest-openjdk-devel` or `default-jdk`"}


def _php(root, where, files):
    here = Path(root) / where
    unit = next((u for u in ("vendor/bin/pest", "vendor/bin/phpunit") if (here / u).exists()), "phpunit")
    lacks = "" if unit != "phpunit" or shutil.which("phpunit") else f"PHPUnit is not there: run `composer install` in {where or 'the project'}"
    return {"test": f'{"php " if "/" in unit else ""}{unit} --log-junit "$DTE_REPORT"', "tests": ["tests/*.php", "*/tests/*.php", "*Test.php"], "tools": ["php"], "uses": ["vendor"],
            "checks": [{"id": "syntax", "run": "find . -name vendor -prune -o -type f -name '*.php' -print0 | xargs -0 -r -n1 php -l >/dev/null"}],
            "missing": lacks if shutil.which("php") else "PHP is not installed: install the package `php-cli`"}


def _dart(root, where, files, tool="dart"):
    ready = (Path(root) / where / ".dart_tool/package_config.json").exists()
    lacks = f"{NAMES[tool]} is not installed: see https://docs.flutter.dev/get-started" if tool == "flutter" else "Dart is not installed: see https://dart.dev/get-dart"
    # from what was downloaded before: a fresh checkout is newer than the resolution beside it, and would be resolved again on the network
    get = f"{tool} pub get --offline >/dev/null"
    test = f"{get} && {JUNIT} dart " + ("flutter test --no-pub --machine" if tool == "flutter" else "dart test --reporter json")
    return {"test": test, "tests": ["test/*.dart", "*/test/*.dart", "integration_test/*.dart"], "tools": [tool], "uses": [".dart_tool"],
            "checks": [{"id": "build", "run": f"{get} && " + ("flutter analyze --no-pub --no-fatal-infos --no-fatal-warnings" if tool == "flutter" else "dart analyze --no-fatal-warnings")}],
            "missing": lacks if not shutil.which(tool) else "" if ready else f"its packages are not there: run `{'flutter test' if tool == 'flutter' else 'dart pub get'}` once in {where or 'the project'}"}


def _builtin(name):
    return lambda root, where, files: {**profiles.BUILTIN[name], "missing": profiles.missing_tool(name)}


HOW = {"python": _python, "node": _node, "maven": _maven, "gradle": _gradle, "php": _php, "dart": _dart, "rust": _builtin("rust"), "go": _builtin("go"),
       "flutter": lambda *a: _dart(*a, tool="flutter")}


def part(kind, root, where="", files=()):
    """How one part of the project is built and tested."""
    found = {"uses": [], "tools": [], "checks": [], "missing": "", "unknown": "", **HOW[kind](root, where, files)}
    return {**found, "kind": kind, "where": where, "tests": _prefixed(where, found["tests"])}


def parts(root, files):
    """The manifests of a project: [(kind, folder)], the outermost of each kind. A workspace's members belong to it."""
    found = []
    for path in sorted((f for f in files if f.count("/") < DEEPEST and not SKIPPED.search(f)), key=lambda f: (f.count("/"), f)):
        where, _, name = path.rpartition("/")
        for kind, names in MANIFESTS:
            if name not in names:
                continue
            if kind == "flutter" and not re.search(r"^\s*sdk:\s*flutter\s*$", _text(root, path), re.M):
                kind = "dart"
            kin = {"dart", "flutter"} if kind in ("dart", "flutter") else {"maven", "gradle"} if kind in ("maven", "gradle") else {kind}
            inside = lambda w: not w or where == w or where.startswith(f"{w}/")
            # the folders a Flutter application carries for each system are its own, whatever builds them
            if not any(inside(w) and (k in kin or k == "flutter") for k, w in found):
                found.append((kind, where))
    return sorted(found, key=lambda x: x[1].count("/") + bool(x[1]))[:MOST]


def _within(f, where):
    return not where or f.startswith(f"{where}/")


def _joined(each):
    """One command that runs every part in its own folder and gathers what they reported."""
    lines = ["r=0"]
    for n, p in enumerate(each):
        none = " || [ $? = 5 ]" if p["kind"] == "python" else ""             # pytest found none: the others may have them
        lines.append(f"( cd {shlex.quote(p['where'] or '.')} && export DTE_REPORT=\"$DTE_REPORT.{n}\" && {{ {p['test']}{none}; }} ) || r=1")
    return "; ".join([*lines, f'{JUNIT} merge {len(each)} || r=1', "exit $r"])


def profile(each):
    """The quality profile of these parts."""
    only = each[0] if len(each) == 1 and not each[0]["where"] else None
    at = lambda p, run: f"cd {shlex.quote(p['where'])} && {run}" if p["where"] else run
    out = {"name": "+".join(dict.fromkeys(p["kind"] for p in each)), "auto": True, "test": only["test"] if only else _joined(each),
           "tests": list(dict.fromkeys(g for p in each for g in p["tests"])),
           "checks": [{"id": c["id"] if only else f"{c['id']}-{n}", "run": at(p, c["run"])} for n, p in enumerate(each) for c in p["checks"]],
           "uses": [f"{p['where']}/{u}" if p["where"] else u for p in each for u in p["uses"]], "tools": sorted({t for p in each for t in p["tools"]}),
           "parts": [{"kind": p["kind"], "where": p["where"]} for p in each]}
    files = {*(f for p in each for f in p.get("files", ())), *([str(profiles.JUNIT_RUN)] if "junit_run.py" in out["test"] else [])}
    return {**out, "files": sorted(files)} if files else out


def look(root, files):
    """What is there and how it is tested:
    {"profile": None when nothing can be told, "languages": what was found in words, "missing": why its tests cannot run on this computer,
     "ask": what only the owner can say, "left": parts without tests, which nothing runs, "empty": there is no code yet}."""
    files = [f for f in files if f]
    code = [f for f in files if not SKIPPED.search(f)]
    found = parts(root, code)
    if not found:
        known = [(sum(f.endswith(ends) for f in code), kind) for kind, ends in LOOSE.items()]
        most, kind = max(known, key=lambda x: x[0])
        others = [OTHER[e] for f in code if (e := Path(f).suffix.lower()) in OTHER]
        if others and len(others) > most:
            name = max(set(others), key=others.count)
            return {"profile": None, "languages": [name], "missing": "", "ask": f"this project is written in {name}", "left": [], "empty": False}
        if not most:
            return {"profile": None, "languages": [], "missing": "", "ask": "", "left": [], "empty": True}
        if kind in ("maven", "php", "dart", "rust"):
            tested = kind == "php" and any(fnmatchcase(f, "*Test.php") for f in code)
            if not tested:
                return {"profile": None, "languages": [NAMES[kind].split(" (")[0]], "missing": "", "left": [], "empty": False,
                        "ask": f"there is {NAMES[kind].split(' (')[0]} code, and no build file that says how it is tested"}
        found = [(kind, "")]
    each = [part(kind, root, where, code) for kind, where in found]
    tested = [p for p in each if any(fnmatchcase(f, g) for f in code if _within(f, p["where"]) for g in p["tests"])]
    chosen = tested or each[:1]
    word = lambda p: NAMES[p["kind"]] + (f" in {p['where']}/" if p["where"] else "")
    return {"profile": profile(chosen), "languages": [word(p) for p in each], "missing": "; ".join(f"{word(p)}: {p['missing']}" for p in chosen if p["missing"]),
            "ask": "; ".join(f"{word(p)}: {p['unknown']}" for p in chosen if p["unknown"]), "left": [word(p) for p in each if p not in chosen], "empty": False}


def decided(kind):
    """The profile of a project that has nothing yet and will be of this kind."""
    return profile([part(kind, "/nonexistent")])


def choices():
    """What the CTO is told of each stack: how its tests are run, which files are tests, and what this computer lacks for it."""
    out = []
    for kind in NEW:
        p, lacks = decided(kind), available(kind)
        out.append(f"- {kind} ({NAMES[kind]}): " + (f"NOT POSSIBLE HERE NOW: {lacks}" if lacks else f"tests are files like {', '.join(p['tests'][:4])}, run by `{p['test']}`"))
    return "\n".join(out)


def available(kind):
    """What is missing on this computer to begin a project of this kind, or ""."""
    return {"python": lambda: _python("/nonexistent", "", ())["missing"], "php": lambda: part("php", "/nonexistent")["missing"],
            "dart": lambda: "" if shutil.which("dart") else part("dart", "/nonexistent")["missing"],
            "flutter": lambda: "" if shutil.which("flutter") else part("flutter", "/nonexistent")["missing"]}.get(kind, lambda: part(kind, "/nonexistent")["missing"])()
