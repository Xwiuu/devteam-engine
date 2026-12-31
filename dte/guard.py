"""Write confinement for workers and acceptance commands with bubblewrap. NOT a sandbox: network, $HOME and
other services of the same user stay reachable. What it guarantees is in docs/dte-s03/spec.md."""
import os, shutil, subprocess, tempfile
from pathlib import Path
from .gitio import git

PACKAGE = Path(__file__).resolve().parents[1]
# What another Claude session (the reviewer's) would load or execute. Only what exists can be protected: nothing is
# created in the user's configuration. Transcripts, credentials and ~/.claude.json stay writable (the CLI needs them).
CLAUDE_CONFIG = (".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md", ".claude/hooks",
                 ".claude/skills", ".claude/agents", ".claude/commands", ".claude/plugins", ".claude/rules",
                 ".claude/output-styles", ".local/bin", ".local/share/claude")


def available():
    if not shutil.which("bwrap"):
        return False
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run(["bwrap", "--dev-bind", "/", "/", "--ro-bind", d, d, "sh", "-c", f"echo x > {d}/probe"],
                           capture_output=True)
        return r.returncode != 0 and not os.path.exists(f"{d}/probe")


class Guard:
    def __init__(self, project):
        self.p = project
        self.common = Path(git(project.repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))

    def __call__(self, argv, writable):
        hooks, config = self.common / "hooks", self.common / "config"
        hooks.mkdir(exist_ok=True)
        args = ["bwrap", "--dev-bind", "/", "/", "--ro-bind", self.p.repo, self.p.repo,
                "--bind", self.common, self.common, "--ro-bind", hooks, hooks, "--ro-bind", config, config,
                "--ro-bind", self.p.state, self.p.state, "--ro-bind", PACKAGE, PACKAGE]
        for name in CLAUDE_CONFIG:                  # before the writable paths, which must win
            if (path := Path.home() / name).exists():
                args += ["--ro-bind", path.resolve(), path.resolve()]
        # control channels that would let a worker act outside the confinement
        relocated = os.environ.get("XDG_CONFIG_HOME")
        for hidden in (Path.home() / ".config/herdr", relocated and Path(relocated) / "herdr",
                       os.environ.get("XDG_RUNTIME_DIR"), f"/tmp/tmux-{os.getuid()}"):
            if hidden and Path(hidden).is_dir():
                args += ["--tmpfs", hidden]
        for path in writable:
            args += ["--bind", path, path]
        return [str(a) for a in [*args, "--", *argv]]
