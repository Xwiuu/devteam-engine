"""Herdr backend, public CLI only. Geometry is reconciled with `pane move`, which keeps processes alive;
`layout.apply` recreates panes and must never be used on a live workspace."""
import json, os, shlex, subprocess, time
from pathlib import Path
from . import procs

ORDER = ["CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE"]
ROW_OF = {"CTO": 0, "PE": 0, "DEVOPS": 2, "QA": 2, "SECURITY": 2, "RELEASE": 2}
HEIGHTS = (0.3, 0.45, 0.25)


def ours(label):
    return label in ROW_OF or str(label).startswith("w-")


def wanted_rows(names):
    """Rows of names: command roles, then workers (only if any), then the operations roles."""
    rows = [[n for n in ORDER if n in names and ROW_OF[n] == 0], sorted(n for n in names if n.startswith("w-")),
            [n for n in ORDER if n in names and ROW_OF[n] == 2]]
    return [r for r in rows if r]


def rows_of(panes, ids):
    rows = {}
    for p in panes:
        if p["pane_id"] in ids:
            rows.setdefault(p["rect"]["y"], []).append((p["rect"]["x"], p["pane_id"]))
    return [[i for _, i in sorted(rows[y])] for y in sorted(rows)]


class Herdr:
    def __init__(self, session, state, start_timeout=20):
        self.session, self.state, self.start_timeout = session, Path(state), start_timeout

    def cli(self, *args, check=True):
        r = subprocess.run(["herdr", *args, "--session", self.session], capture_output=True, text=True, timeout=30)
        if check and r.returncode:
            raise RuntimeError(f"herdr {' '.join(args[:2])}: {(r.stdout + r.stderr).strip()[:300]}")
        return r

    def result(self, *args):
        return json.loads(self.cli(*args).stdout)["result"]

    def raw(self):
        r = self.cli("pane", "list", check=False)
        return None if r.returncode else json.loads(r.stdout)["result"]["panes"]

    def ensure(self):
        if self.raw() is not None:
            return
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DTE_OWNER", "DTE_UNIT"))}
        with open(self.state / "herdr.log", "a") as log:            # own session: outlives the controller
            subprocess.Popen(["herdr", "server", "--session", self.session], stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, start_new_session=True, env=env)
        deadline = time.monotonic() + 10
        while self.raw() is None:
            if time.monotonic() > deadline:
                raise RuntimeError("herdr server did not start")
            time.sleep(0.1)

    def panes(self):
        return {p["label"]: p.get("agent_status", "unknown") for p in self.raw() or [] if ours(p.get("label", ""))}

    def ids(self):
        return {p["label"]: p["pane_id"] for p in self.raw() or [] if ours(p.get("label", ""))}

    def _layout(self, pane):
        return self.result("pane", "layout", "--pane", pane)["layout"]["panes"]

    def _new_pane(self):
        panes = self.raw()
        if not panes:
            self.cli("workspace", "create", "--cwd", str(self.state), "--label", "dte")
            return self.raw()[0]["pane_id"]
        if not self.ids() and len(panes) == 1 and not panes[0].get("label"):
            return panes[0]["pane_id"]
        by_area = max(self._layout(panes[0]["pane_id"]), key=lambda p: p["rect"]["width"] * p["rect"]["height"])
        direction = "right" if by_area["rect"]["width"] > 2.5 * by_area["rect"]["height"] else "down"
        return self.result("pane", "split", by_area["pane_id"], "--direction", direction, "--no-focus",
                           "--cwd", str(self.state))["pane"]["pane_id"]

    def open(self, name, row, argv, env, cwd):
        self.close(name)
        script = self.state / "launch" / f"{name}.sh"
        script.parent.mkdir(exist_ok=True)
        exports = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in env.items())
        script.write_text(f"{exports}export DTE_ROOT=$$\ncd {shlex.quote(str(cwd))} && exec {shlex.join(map(str, argv))}\n")
        pane = self._new_pane()
        self.cli("pane", "rename", pane, name)
        # the only input ever typed: one fixed line into the shell this call has just created
        self.cli("pane", "run", pane, f"exec sh {shlex.quote(str(script))}")
        deadline = time.monotonic() + self.start_timeout
        while not procs.snapshot().unit(env["DTE_OWNER"], env["DTE_UNIT"]):
            if time.monotonic() > deadline:
                raise RuntimeError(f"{name} did not start")
            time.sleep(0.2)
        self.arrange()

    def arrange(self):
        ids = self.ids()
        if len(ids) < 2:
            return
        want = [[ids[n] for n in row] for row in wanted_rows(ids)]
        anchor = want[0][0]
        if rows_of(self._layout(anchor), set(ids.values())) == want:
            return
        tab = next(p["tab_id"] for p in self.raw() if p["pane_id"] == anchor)
        for pane in [p for row in want for p in row if p != anchor]:
            self.cli("pane", "move", pane, "--new-tab", "--no-focus")
        put = lambda pane, how, target, ratio: self.cli("pane", "move", pane, "--tab", tab, "--split", how,
                                                        "--target-pane", target, "--ratio", f"{ratio:.3f}", "--no-focus")
        heights = HEIGHTS if len(want) == 3 else (0.6, 0.4)
        for i in range(1, len(want)):
            put(want[i][0], "down", want[i - 1][0], heights[i - 1] / sum(heights[i - 1:]))
        for row in want:
            for k in range(1, len(row)):
                put(row[k], "right", row[k - 1], 1 / (len(row) - k + 1))

    def close(self, name):
        if pane := self.ids().get(name):
            self.cli("pane", "close", pane, check=False)

    def read(self, name):
        pane = self.ids().get(name)
        return self.cli("pane", "read", pane, "--source", "visible", check=False).stdout if pane else ""

    def attach_command(self):
        return ["herdr", "--session", self.session]

    def diagnostics(self):
        version = subprocess.run(["herdr", "--version"], capture_output=True, text=True).stdout.strip()
        panes = self.raw()
        return {"version": version, "server": panes is not None, "panes": len(panes or [])}

    def shutdown(self):
        subprocess.run(["herdr", "session", "stop", self.session], capture_output=True, timeout=30)
