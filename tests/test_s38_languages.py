"""What a project is made of is told by its files, and its real tests run in the sandbox. REAL bubblewrap; REAL toolchains where this
computer has them (DTE_TOOLCHAINS names a folder with more: docs/guide/quality.md), no model."""
import glob, json, os, shutil, subprocess
from pathlib import Path
import pytest
from dte import delivery, detect, guard, profiles, sandbox, policy
from dte.project import Project
from test_core import git

needs_bwrap = pytest.mark.skipif(not guard.available(), reason="bubblewrap cannot confine here")
MORE = os.environ.get("DTE_TOOLCHAINS", "")


def tree(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return list(files)


@pytest.mark.parametrize("files,languages,command", [
    ({"pom.xml": "<project/>", "src/test/java/ATest.java": ""}, ["Java (Maven)"], "mvn -o"),
    ({"pom.xml": "", "mvnw": "", "core/pom.xml": "", "web/pom.xml": "", "core/src/test/java/A.java": ""}, ["Java (Maven)"], "sh ./mvnw -o"),
    ({"build.gradle.kts": "", "settings.gradle.kts": "", "gradlew": "", "app/build.gradle.kts": ""}, ["Java/Kotlin (Gradle)"], "sh ./gradlew --offline"),
    ({"pubspec.yaml": "name: a\ndependencies:\n  flutter:\n    sdk: flutter\n", "android/build.gradle": "", "test/a_test.dart": ""}, ["Flutter"], "flutter test --no-pub --machine"),
    ({"pubspec.yaml": "name: a\n", "test/a_test.dart": ""}, ["Dart"], "dart test --reporter json"),
    ({"composer.json": "{}", "tests/ATest.php": ""}, ["PHP"], "--log-junit"),
    ({"go.mod": "module a\n"}, ["Go"], "go test -json"), ({"Cargo.toml": ""}, ["Rust"], "cargo test"),
    ({"main.py": "", "test_main.py": ""}, ["Python"], "pytest"), ({"requirements.txt": ""}, ["Python"], "pytest"),
    ({"package.json": '{"scripts":{"test":"vitest --coverage"}}', "a.test.ts": ""}, ["JavaScript/TypeScript"], "vitest run"),
    ({"package.json": '{"scripts":{"test":"jest --runInBand"}}'}, ["JavaScript/TypeScript"], "jest --runInBand"),
    ({"package.json": '{"devDependencies":{"mocha":"1"}}'}, ["JavaScript/TypeScript"], "mocha --reporter xunit"),
    ({"package.json": "{}"}, ["JavaScript/TypeScript"], "node --test")])
def test_a_project_says_itself_how_it_is_tested(tmp_path, files, languages, command):
    found = detect.look(tmp_path, tree(tmp_path, files))
    assert found["languages"] == languages and not found["ask"] and not found["empty"] and command in found["profile"]["test"], found


def test_a_project_of_several_languages_runs_the_tests_of_each_and_names_what_has_none(tmp_path):
    files = tree(tmp_path, {"backend/pyproject.toml": "", "backend/tests/test_a.py": "", "web/package.json": "{}", "web/a.test.js": "", "tool/go.mod": "", "web/node_modules/x/package.json": "{}"})
    found = detect.look(tmp_path, files)
    assert found["languages"] == ["Python in backend/", "Go in tool/", "JavaScript/TypeScript in web/"] and found["left"] == ["Go in tool/"]
    assert found["profile"]["name"] == "python+node" and {"backend/tests/*.py", "web/*.test.js"} <= set(found["profile"]["tests"])


@pytest.mark.parametrize("files,ask,empty", [
    ({}, False, True), ({"README.md": "x", ".gitignore": ""}, False, True), ({"Gemfile": "", "lib/a.rb": ""}, True, False), ({"src/A.java": ""}, True, False),
    ({"package.json": '{"scripts":{"test":"playwright test"}}'}, True, False)])
def test_only_what_no_file_says_is_asked(tmp_path, files, ask, empty):
    found = detect.look(tmp_path, tree(tmp_path, files))
    assert bool(found["ask"]) == ask and found["empty"] == empty


def test_what_is_missing_is_said_with_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None)
    for files, said in (({"pom.xml": ""}, "install"), ({"composer.json": "{}"}, "php-cli"), ({"pubspec.yaml": "x: 1"}, "dart.dev"), ({"package.json": '{"scripts":{"test":"jest"}}'}, "npm install")):
        where = tmp_path / str(len(list(tmp_path.iterdir())))
        assert said in detect.look(where, tree(where, files))["missing"]


def run(tmp_path, monkeypatch, files, extra=lambda repo: None):
    """The project's own detected tests, run as the controller runs them: strict sandbox, fresh checkout, no network."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main"); git(repo, "config", "user.name", "t"); git(repo, "config", "user.email", "t@t")
    tree(repo, files)
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "c")
    extra(repo)
    p = Project.init(repo)
    found = detect.look(repo, git(repo, "ls-files").split("\n"))
    assert found["profile"] and not found["missing"], found
    profiles.save(p.state, found["profile"])
    policy.trust(p.state, repo)
    wrap = sandbox.Sandbox(p, {**policy.load(p.state), "memory_max_mib": 0, "tasks_max": 0})
    sha = git(repo, "rev-parse", "HEAD")
    for check in found["profile"]["checks"]:
        from dte import release
        gate = release.judge(p, wrap, sha, sha, {"QA": ["true"], "DEVOPS": [check["run"]]}, {}, [])["DEVOPS"]
        assert gate["state"] == "PASS", print(gate["evidence"])
    return delivery.count_tests(p, sha, found["profile"], wrap, 170)


@needs_bwrap
@pytest.mark.parametrize("bad", (False, True))
def test_two_languages_are_counted_together_in_the_sandbox(tmp_path, monkeypatch, bad):
    files = {"api/pyproject.toml": "", "api/tests/test_a.py": f"def test_a():\n    assert {not bad}\n", "web/package.json": "{}",
             "web/a.test.js": "const {test}=require('node:test'); test('a',()=>{}); test('b',()=>{});"}
    code, tests = run(tmp_path, monkeypatch, files)
    assert (code, tests) == ((1, 0) if bad else (0, 3))


@needs_bwrap
@pytest.mark.skipif(not shutil.which("node"), reason="no node")
def test_packages_installed_beside_the_code_are_seen_and_never_written(tmp_path, monkeypatch):
    files = {"package.json": '{"scripts":{"test":"node --test"}}', ".gitignore": "node_modules/\n",
             "a.test.js": "const {test}=require('node:test'); require('dep'); try{require('fs').writeFileSync('node_modules/planted','x')}catch{}; test('a',()=>{});"}
    def install(repo):
        tree(repo, {"node_modules/dep/index.js": "", "node_modules/dep/package.json": '{"name":"dep"}'})
    assert run(tmp_path, monkeypatch, files, install) == (0, 1)
    assert not (tmp_path / "repo/node_modules/planted").exists()


SUM = {"src/main/java/Sum.java": "public class Sum { static int add(int a,int b){return a+b;} }",
       "src/test/java/SumTest.java": "import org.junit.jupiter.api.*;\nclass SumTest { @Test void adds(){ Assertions.assertEquals(5,Sum.add(2,3)); } }\n"}


@needs_bwrap
@pytest.mark.skipif(not MORE, reason="DTE_TOOLCHAINS is not set")
@pytest.mark.parametrize("kind", ("maven", "gradle", "php", "dart", "flutter", "vitest", "jest", "mocha"))
def test_real_toolchains_run_offline_in_the_sandbox(tmp_path, monkeypatch, kind):
    """Each one with what its own `install` left in a HOME made for this, where a person's would be."""
    more, home = Path(MORE), tmp_path / "home"
    home.mkdir()
    for v in ("HOME", "PUB_CACHE"):
        monkeypatch.setenv(v, str(home if v == "HOME" else home / ".pub-cache"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    def tool(source, *bins):
        place = home / "sdk" / Path(source).name
        place.parent.mkdir(exist_ok=True)
        subprocess.run(["cp", "-a", "--reflink=auto", source, place], check=True)
        monkeypatch.setenv("PATH", f"{place}/bin:{os.environ['PATH']}")
    def quiet(where, *command):
        r = subprocess.run(command, cwd=where, capture_output=True, text=True, timeout=170)
        assert r.returncode == 0, (r.stdout + r.stderr)[-1500:]
    own = more / "w"
    extra = lambda repo: None
    if kind == "maven":
        tool(glob.glob(f"{more}/mvn/apache*")[0])
        shutil.copytree(own / "m2", home / ".m2/repository", dirs_exist_ok=True) if (own / "m2").exists() else None
        files = {**SUM, "pom.xml": (own / "mvn/pom.xml").read_text(),
                 ".mvn/maven.config": f"-Dmaven.repo.local={home}/.m2/repository\n",          # Java asks the account, not $HOME, where HOME is
                 ".gitignore": "target/\n"}
        extra = lambda repo: quiet(repo, "mvn", "-q", "-B", f"-Dmaven.repo.local={home}/.m2/repository", "test")
    elif kind == "gradle":
        tool(glob.glob(f"{more}/gradle/gradle*")[0])
        files = {**SUM, **{n: (own / "gradle" / n).read_text() for n in ("build.gradle", "settings.gradle")}, ".gitignore": "build/\n.gradle/\n"}
        extra = lambda repo: quiet(repo, "env", f"GRADLE_USER_HOME={home}/.gradle", "gradle", "--no-daemon", "-q", "test")
    elif kind == "php":
        files = {n: (own / "php" / n).read_text() for n in ("composer.json", "phpunit.xml", "src/Sum.php", "tests/SumTest.php")} | {".gitignore": "vendor/\n"}
        def extra(repo):
            (repo / "vendor/bin").mkdir(parents=True); shutil.copy(more / "php/phpunit.phar", repo / "vendor/bin/phpunit")
    elif kind in ("dart", "flutter"):
        tool(more / ("dart/dart-sdk" if kind == "dart" else "flutter/flutter"))
        for resolved in home.glob("sdk/flutter/**/.dart_tool/package_config.json"):          # with the packages of the HOME it was first used in
            resolved.unlink()
        where = own / ("dart" if kind == "dart" else "fl")
        files = {**{n: (where / n).read_text() for n in ("pubspec.yaml", "pubspec.lock")}, ".gitignore": ".dart_tool/\nbuild/\n"} | {str(f.relative_to(where)): f.read_text() for d in ("lib", "test") for f in (where / d).rglob("*.dart")}
        extra = lambda repo: [quiet(repo, kind, *c) for c in ([["pub", "get"]] if kind == "dart" else [["test"]])]        # Flutter downloads its own test tool then
    else:
        where = more / "js" / {"vitest": "vi", "jest": "je", "mocha": "mo"}[kind]
        files = {n: (where / n).read_text() for n in ("package.json", "add.js", "test/add.test.js")} | {".gitignore": "node_modules/\n"}
        extra = lambda repo: shutil.copytree(where / "node_modules", repo / "node_modules", symlinks=True)
    code, tests = run(tmp_path, monkeypatch, files, extra)
    assert code == 0 and tests == 1, (code, tests)


def test_looking_at_a_project_runs_nothing_of_it(tmp_path):
    """Its files are only read: `dte tui` looks before the owner says the folder is trusted."""
    ran = tmp_path / "ran"
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "pytest.py").write_text(f"open({str(ran)!r}, 'w')\n")
    python = tmp_path / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f"#!/bin/sh\ntouch {ran}\n"); python.chmod(0o755)
    here = os.getcwd()
    os.chdir(tmp_path)
    try:
        found = detect.look(tmp_path, ["app.py", "pytest.py"])
    finally:
        os.chdir(here)
    assert not ran.exists() and "venv" not in found["profile"]["test"]
    (tmp_path / "venv/lib/python3.14/site-packages/pytest").mkdir(parents=True); (tmp_path / "venv/lib/python3.14/site-packages/pytest/__init__.py").write_text("")
    assert "venv/bin/python -m pytest" in detect.look(tmp_path, ["app.py", "pytest.py"])["profile"]["test"] and not ran.exists()


def test_a_manifest_made_to_break_the_reader_is_only_not_understood(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts":' + "[" * 200000)
    detect.look(tmp_path, ["package.json"])


def test_a_python_that_the_sandbox_does_not_see_is_not_the_one_asked(tmp_path, monkeypatch):
    other = tmp_path / "pyenv/python3"
    other.parent.mkdir()
    other.write_text(f"#!/bin/sh\ntouch {tmp_path}/asked\n"); other.chmod(0o755)
    monkeypatch.setenv("PATH", f"{other.parent}:{os.environ['PATH']}")
    detect._has_pytest()
    assert not (tmp_path / "asked").exists()
