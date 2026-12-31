"""S15: provisioning, diagnosis and installation. The `claude` here is a script, no account is involved."""
import os, stat, subprocess, sys
from pathlib import Path

import pytest

from dte import broker, login
from test_cli import dte
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "sk-ant-oat01-" + "Ab9_-" * 19


@pytest.fixture
def signing(tmp_path, monkeypatch):
    def cli(body):
        path = tmp_path / "bin/claude"
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"#!{sys.executable}\nimport sys, time, os\nassert sys.argv[1:] == ['setup-token']\n{body}\n")
        path.chmod(0o755)
        monkeypatch.setenv("DTE_CLAUDE_BIN", str(path))
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(tmp_path / "run/dte/claude.token"))
    cli(f"print('\\x1b[1mhttps://example.test/sign?a=b\\x1b[0m', flush=True); time.sleep(1); print('\\x1b[33m{TOKEN}\\x1b[0m')")
    return cli


def test_login_stores_a_private_token_and_never_shows_it(signing, tmp_path):
    said = []
    path = login.login(say=said.append, timeout=20)
    assert path.read_text() == TOKEN and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700 and broker.read_credential(path) == (TOKEN, "")
    assert "https://example.test/sign?a=b" in "".join(said) and "sk-ant" not in "".join(said)
    assert [f.name for f in path.parent.iterdir()] == ["claude.token"]


def test_a_second_login_does_not_create_another_token_unless_asked(signing, tmp_path):
    login.login(say=lambda _: None, timeout=20)
    signing("open(%r, 'w').close()" % str(tmp_path / "ran"))
    with pytest.raises(login.Failed, match="--force"):
        login.login(say=lambda _: None, timeout=20)
    assert not (tmp_path / "ran").exists()


def test_a_token_written_in_two_halves_is_not_cut(signing):
    signing(f"sys.stdout.write({TOKEN[:70]!r}); sys.stdout.flush(); time.sleep(0.2); print({TOKEN[70:]!r})")
    assert login.login(say=lambda _: None, timeout=20).read_text() == TOKEN


def test_a_pasted_code_reaches_the_cli(signing, tmp_path):
    signing(f"code = input('Paste code: '); print({TOKEN!r} if code == 'the-code' else 'wrong')")
    r, w = os.pipe()
    os.write(w, b"the-code\n")
    with os.fdopen(r) as typed:
        assert login.login(say=lambda _: None, timeout=20, typed=typed).read_text() == TOKEN
    os.close(w)


def test_a_failed_or_misplaced_login_leaves_nothing(signing, tmp_path, monkeypatch):
    signing("print('no subscription'); sys.exit(1)")
    with pytest.raises(login.Failed, match="without a token"):
        login.login(say=lambda _: None, timeout=20)
    signing("time.sleep(60)")
    with pytest.raises(login.Failed, match="in time"):
        login.login(say=lambda _: None, timeout=1)
    repo = make_repo(tmp_path / "repo")
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(repo / "claude.token"))
    with pytest.raises(login.Failed, match="repository"):
        login.login(say=lambda _: None, timeout=20)
    assert not (tmp_path / "run").exists() and not (repo / "claude.token").exists()


def test_login_belongs_to_the_owner_not_to_an_agent(signing, tmp_path, monkeypatch):
    monkeypatch.setenv("DTE_UNIT", "CTO")
    assert "operator" in dte("login", cwd=tmp_path, tmp=tmp_path, ok=False)


def test_doctor_works_before_any_project_and_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(tmp_path / "none"))
    out = dte("doctor", cwd=tmp_path, tmp=tmp_path, ok=False)
    assert "FAIL model credential" in out and "dte login" in out and "no project here" in out
    repo = make_repo(tmp_path / "r")
    dte("init", cwd=repo, tmp=tmp_path)
    assert "not trusted" in dte("doctor", cwd=repo, tmp=tmp_path, ok=False)


def test_the_version_is_stated_once(tmp_path):
    import dte as package
    assert package.__version__ in dte("--version", cwd=tmp_path, tmp=tmp_path)
    assert "dte.__version__" in (ROOT / "pyproject.toml").read_text()


def test_install_runs_from_its_own_copy_and_uninstall_keeps_the_state(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {**{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, "HOME": str(home), "XDG_STATE_HOME": str(home / "state")}
    sh = lambda *a, cwd=tmp_path: subprocess.run([str(x) for x in a], cwd=cwd, env=env, capture_output=True, text=True)
    done = sh("bash", ROOT / "install.sh")
    assert done.returncode == 0, done.stderr
    command = home / ".local/bin/dte"
    repo = make_repo(tmp_path / "r")
    for name in ("json.py", "dte/__init__.py"):                     # a repository's own files are never DTE's code
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text("raise SystemExit('code of the repository ran')\n")
    done = sh(command, "init", cwd=repo)
    assert done.returncode == 0, done.stdout + done.stderr
    where = sh("/usr/bin/python3", "-P", "-c", "import dte", cwd=repo)
    assert where.returncode != 0                                    # nothing was put in the system's Python
    assert sh("bash", ROOT / "install.sh").returncode == 0          # again over itself
    assert sh("bash", ROOT / "install.sh", "--uninstall").returncode == 0
    assert not command.exists() and not (home / ".local/share/dte").exists() and list((home / "state/dte").iterdir())


def test_two_versions_side_by_side(tmp_path):
    home = tmp_path / "home"; home.mkdir()
    env = {**{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, "HOME": str(home)}
    sh = lambda *a: subprocess.run([str(x) for x in a], cwd=tmp_path, env=env, capture_output=True, text=True)
    other = tmp_path / "with space/dte3"
    assert sh("bash", ROOT / "install.sh").returncode == 0 and sh("bash", ROOT / "install.sh", "--prefix", other).returncode == 0
    assert sh(other / "bin/dte", "--version").stdout == sh(home / ".local/bin/dte", "--version").stdout != ""
    assert sh("bash", ROOT / "install.sh", "--prefix", other, "--uninstall").returncode == 0
    assert not (other / "bin/dte").exists() and (home / ".local/bin/dte").exists()


def test_install_does_not_replace_a_dte_command_it_did_not_write(tmp_path):
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/dte").write_text("#!/bin/sh\necho mine\n")
    env = {**os.environ, "HOME": str(home)}
    for args in ([], ["--uninstall"]):
        r = subprocess.run(["bash", str(ROOT / "install.sh"), *args], env=env, capture_output=True, text=True)
        assert r.returncode and "mine" in (home / ".local/bin/dte").read_text()
