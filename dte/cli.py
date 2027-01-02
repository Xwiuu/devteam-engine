"""dte init | plan | task add/show/replace | start | attach | status | review | gate | sprint | stop | doctor ...
(`handoff`, `blocked`, `note` and `verdict` are what agents run inside their panes)."""
import argparse, contextlib, json, os, re, shutil, signal, subprocess, sys, time, traceback
from pathlib import Path
from . import __version__, adaptive, assurance, bootstrap, broker, egress, setup, team, budget, context, mission, github, login, release, delivery, diagnose, guard, herdr, identity, insights, memory, modes, policy, procs, profiles, providers, quality, \
    remote, resources, review, sandbox, scheduler, skills, sprint, twin
from .checkpoint import Checkpoints, reconcile
from .claude import Claude
from .controller import Controller, PACKAGE, ROLES
from .gitio import ELSEWHERE, git
from .project import Project, ProjectError
from .records import Records
from .store import Store, ControllerBusy, DuplicateTask, InvalidTransition


class Stop(Exception): pass


def settings(p):
    try:
        return json.loads((p.state / "settings.json").read_text())
    except FileNotFoundError:
        return {"max_workers": resources.DEFAULT_WORKERS, "model": "sonnet", "stall": 900, "unguarded": False,
                "isolation": "strict"}


def confinement(p, cfg):
    """None (no confinement), the write confinement of S03, or the strict sandbox."""
    if cfg["unguarded"]:
        return None
    return guard.Guard(p) if cfg.get("isolation") == "write" else sandbox.Sandbox(p, policy.load(p.state))


def build(p, cfg):
    store = Store(p.state)
    runtime = herdr.Herdr(p.session, p.state)
    wrap = confinement(p, cfg) or (lambda argv, rw: argv)
    claude = Claude(providers.load(p.state)["claude"].get("model") or cfg["model"], p.state)
    adapters = {n: claude if n == "claude" else providers.adapter(n, c.get("model"), p.state)
                for n, c in providers.load(p.state).items()}

    def registry():                              # read on every routing: `dte provider` takes effect at once
        current = providers.load(p.state)
        for name, adapter in adapters.items():
            if name != "claude":
                adapter.model = current[name].get("model")
        return current

    def ladder():                                # what the policy forbids is never chosen: the broker would refuse it
        current = adaptive.load(p.state)
        return {**current, "ladder": adaptive.allowed(current["ladder"], policy.load(p.state)["api_model"])}
    return Controller(p, store, runtime, claude, max_workers=cfg["max_workers"], stall_s=cfg["stall"], wrap=wrap,
                      budget=cfg.get("budget", context.BUDGET), reviewer=cfg.get("review", "pe"), adapters=adapters,
                      registry=registry, cpu=resources.load_per_cpu,
                      budgets=lambda: budget.load(p.state),
                      trusted=lambda: bool(policy.load(p.state)["trusted"]),
                      adapts=ladder, team=lambda role: team.seats(p.state, role),
                      # missions run model-written checks: only where the strict sandbox confines them
                      planner=(lambda items: register(p, items)) if isinstance(wrap, sandbox.Sandbox) else None)


def controller_process(p):
    """The running controller, verified by pid and start time; a stale file is not a controller."""
    try:
        record = json.loads((p.state / "controller.json").read_text())
    except (FileNotFoundError, ValueError):
        return None
    if procs.born(record["pid"]) != record["start"]:
        return None
    return procs.Proc(record["pid"], 0, record["start"], [], "", "", "")


def serve(p):
    store = Store(p.state)
    with store.controller_lock():
        (p.state / "controller.json").write_text(json.dumps({"pid": os.getpid(), "start": procs.born(os.getpid())}))
        ctl, last, ways = build(p, settings(p)), "", None
        if ctl.wrap.__class__ is sandbox.Sandbox:          # the agents' only way to the model API
            (p.state / "net").mkdir(exist_ok=True)
            allowed = ctl.wrap.policy
            api = broker.Broker(p.state / "net/api.sock", broker.credential(), ledger=p.state / "api-usage.json",
                                limits={"model": allowed["api_model"], "requests": allowed["api_max_requests"],
                                        "tokens": allowed["api_max_tokens"], "usd": allowed["api_max_usd"], "plan": allowed["subscription_only"]})
            ways = egress.Ways(p.state, lambda: providers.load(p.state), providers.SPECS,
                               lambda name, host: store.event("project", "egress-refused", f"{name}: {host}"))
        while True:
            try:
                if ways:
                    ways.sync()
                    with contextlib.suppress(OSError, ValueError):       # a ceiling the owner sets holds for the team that is running
                        now = policy.load(p.state)
                        api.limits = {**api.limits, "requests": now["api_max_requests"], "tokens": now["api_max_tokens"], "usd": now["api_max_usd"], "plan": now["subscription_only"]}
                ctl.tick()
                last = ""
            except Exception as e:                      # a failed pass must not end supervision
                if str(e) != last:
                    last = str(e)
                    traceback.print_exc()
                    with contextlib.suppress(OSError):          # a log that cannot be written must not end it either
                        store.event("project", "tick-error", last[:300])
            time.sleep(1)


def environment_problems(cfg, limits=None, used=("claude",)):
    problems = [f"{tool} not found" for tool in ("git", "herdr") if not shutil.which(tool)]
    if "claude" in used and not shutil.which(os.environ.get("DTE_CLAUDE_BIN", "claude")):
        problems.append("claude not found")
    if not cfg["unguarded"] and not guard.available():
        problems.append("bubblewrap cannot confine workers (install it, or start --unguarded knowing the risk)")
    if limits and (limits["memory_max_mib"] or limits["tasks_max"]) and not sandbox.limits_available():
        problems.append("no user systemd scopes for memory/process limits: fix it, or lift them on purpose "
                        "(`dte policy set memory_max_mib 0`, `tasks_max 0`)")
    hooks = Path.home() / ".claude/settings.json"
    if hooks.exists() and "herdr-agent-state" in hooks.read_text():
        problems.append("Herdr's Claude integration is installed: it resumes sessions on its own (uninstall it)")
    return problems


def cmd_start(p, args):
    cfg = settings(p)
    if args.max_workers is not None:
        if args.max_workers > resources.MAX_WORKERS:
            raise Stop(f"too many workers: the maximum is {resources.MAX_WORKERS}")
        cfg["max_workers"] = resources.check_max(args.max_workers)
    cfg.update({k: v for k, v in (("model", args.model), ("stall", args.stall), ("budget", args.budget), ("review", args.review)) if v is not None})
    cfg["unguarded"] = args.unguarded
    cfg["isolation"] = args.isolation or cfg.get("isolation", "strict")
    if controller_process(p):
        print(f"already running: session {p.session} (settings unchanged; `dte attach`)")
        return 0
    allowed = policy.load(p.state)
    if not allowed["trusted"]:
        raise Stop(f"{p.repo} is not trusted: review it, then `dte trust`")
    strict = not cfg["unguarded"] and cfg["isolation"] == "strict"
    if not strict and mission.load(p.state):            # finished ones too: their checks run again as regressions
        raise Stop("this project had a mission, whose checks were written by a model: they only run in the strict sandbox")
    if problems := environment_problems(cfg, allowed if strict else None, setup.named(team.load(p.state)) or ("claude",)):
        raise Stop("; ".join(problems))
    (p.state / "settings.json").write_text(json.dumps(cfg))
    Store(p.state).meta(failing_roles=[], failing_why={})              # what an earlier run said of its panes is not about this one
    env = {k: v for k, v in os.environ.items() if k not in ("DTE_OWNER", "DTE_UNIT")}
    env["PYTHONPATH"] = str(PACKAGE)
    with open(p.state / "controller.log", "a") as log:
        child = subprocess.Popen([sys.executable, "-P", "-m", "dte", "_serve"], cwd=p.repo, env=env, stdout=log,
                                 stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
    runtime, deadline = herdr.Herdr(p.session, p.state), time.monotonic() + 90
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise Stop(f"controller exited: see {p.state / 'controller.log'}")
        if shutil.which("herdr") and {r for r, _ in ROLES} <= {*(open_ := runtime.panes()), *(given_up := Store(p.state).load().get("failing_why", {}))}:
            shut = [f"{r} ({why})" for r, why in given_up.items() if r not in open_]           # whoever only advises does not hold the mission back
            print(f"started: session {p.session}; `dte attach` to open it" + (f"; not open: {', '.join(shut)}" if shut else ""))
            return 0
        time.sleep(0.5)
    waiting = [r for r, _ in ROLES if r not in runtime.panes()]
    why = Store(p.state).load().get("failing_why", {})
    print(f"started: the controller is at work and keeps trying; not open yet: {', '.join(r + (f' ({why[r]})' if r in why else '') for r in waiting) or 'none'}")
    return 0


def cmd_attach(p, args):
    if not controller_process(p):
        raise Stop("not running: `dte start` first")
    command = herdr.Herdr(p.session, p.state).attach_command()
    os.execvp(command[0], command)


def cmd_stop(p, args):
    if os.environ.get("DTE_OWNER") == p.id:
        raise Stop("`dte stop` cannot run inside a pane of this project: it would end itself half way")
    store, runtime = Store(p.state), herdr.Herdr(p.session, p.state)
    if running := controller_process(p):
        if procs.terminate([running], grace=10):
            raise Stop("controller did not stop")
    build(p, {**settings(p), "unguarded": True}).park()
    if shutil.which("herdr"):
        for name in runtime.panes():
            runtime.close(name)
    left = procs.terminate(procs.snapshot().owned(p.id))
    # only now: a live worker can fight the copy of its work
    for tid, t in () if left else store.load()["tasks"].items():
        tree = p.state / "worktrees" / tid
        if t["task"] == "RUNNING" and tree.exists():
            wrap = confinement(p, settings(p))
            if collect := getattr(wrap, "collect", None):
                collect(tid)
            print(f"{tid}: work preserved at {delivery.snapshot_work(p.repo, tree, f'{tid}-stop', wrap)}")
    if shutil.which("herdr"):
        runtime.shutdown()
    if left:
        raise Stop(f"processes of this project still alive: {[x.pid for x in left]}")
    print("stopped; tasks and worktrees kept")
    return 0


def cmd_status(p, args):
    store = Store(p.state)
    data, snap = store.load(), procs.snapshot()
    running = controller_process(p)
    panes = herdr.Herdr(p.session, p.state).panes() if running and shutil.which("herdr") else {}
    mib, psi = resources.available_mib(), resources.pressure()
    print(f"project: {p.repo}\nsession: {p.session}\ncontroller: {'running' if running else 'stopped'}")
    print(f"resources: {mib} MiB available, pressure {psi}; ceiling {settings(p)['max_workers']} workers")
    if data.get("failing_roles"):
        print("permanent roles that do not open: " + "; ".join(f"{r}: {data.get('failing_why', {}).get(r, 'see events.jsonl')}" for r in data["failing_roles"]))
    for name, entry in data.get("down", {}).items():
        if entry["until"] is None:
            print(f"provider down: {name} ({entry['class']}); after fixing it: dte provider reset {name}")
        elif entry["until"] > time.time():
            print(f"provider down: {name} ({entry['class']}) for {int(entry['until'] - time.time())} s")
    if data.get("admission"):
        print(f"admission blocked: {data['admission']}")
    print(f"\n{'UNIT':10} {'PROCESS':10} TERMINAL")
    for role, _ in ROLES:
        sid = data.get("roles", {}).get(role)
        n = len(snap.agents(p.id, role, sid)) if sid else 0
        print(f"{role:10} {('ABSENT', 'ALIVE', 'DUPLICATE')[min(n, 2)]:10} {panes.get(role, 'NONE')}")
    print(f"\n{'TASK':8} {'TASK_STATE':10} {'DELIVERY':11} {'REVIEW':17} {'PROCESS':10} {'TERMINAL':9} {'PROVIDER':9} ATTENTION")
    for tid, t in data["tasks"].items():
        n = len(snap.agents(p.id, f"w-{tid}", t["session"]))
        terminal = panes.get(f"w-{tid}", "NONE")
        if terminal != "NONE" and not n:
            terminal = "SHELL"
        print(f"{tid:8} {t['task']:10} {t['delivery']:11} {t.get('review') or '-':17} "
              f"{('ABSENT', 'ALIVE', 'DUPLICATE')[min(n, 2)]:10} {terminal:9} "
              f"{t.get('provider') or '-':9} {(t['attention'] or t.get('waiting', ''))[:100]}")
    strays = [(x.pid, x.cwd) for tid in data["tasks"] for x in snap.unknown_inside(p.state / "worktrees" / tid, p.id)]
    if strays:
        print(f"\nunknown processes in worktrees (never terminated by DTE): {strays}")
    return 0


def cmd_provider(p, args):
    if args.action == "list":
        down, reasons = Store(p.state).load().get("down", {}), []
        print(f"{'PROVIDER':10} {'PRIORITY':8} {'STATE':28} {'VERSION':28} CAPABILITIES")
        for name, cfg in providers.load(p.state).items():
            adapter = providers.adapter(name, cfg.get("model"), p.state)
            installed, why = adapter.availability()
            entry = down.get(name)
            current = entry and (entry["until"] is None or entry["until"] > time.time())
            state = (why if not installed else "not authorized" if not cfg["authorized"]
                     else f"down: {entry['class']}" if current else "ready")
            if len(state) > 28:
                reasons.append(f"{name}: {state}")
                state = "unavailable, see below"
            version = (adapter.version() or "?") if cfg["authorized"] else "-"      # unauthorized CLIs are not run
            print(f"{name:10} {cfg['priority']:<8} {state:28} {version:28} {' '.join(sorted(adapter.capabilities)) or '-'}")
        print("".join(f"\n{r}" for r in reasons), end="\n" if reasons else "")
        return 0
    if args.action == "login":
        return setup.sign_in(p.state, args.name)
    if args.action == "reset":
        if args.name not in providers.DEFAULTS:
            raise Stop(f"unknown provider: {args.name}")
        build(p, {**settings(p), "unguarded": True}).reset_provider(args.name)
        print(f"{args.name}: cleared")
        return 0
    changes = {"authorized": args.action == "enable"}
    if args.action == "enable":
        changes.update({k: v for k in providers.SETTINGS if k != "authorized" and (v := getattr(args, k)) is not None})
    providers.save(p.state, args.name, **changes)
    team.directly(p.state, args.name, args.action == "enable")
    Store(p.state).event("project", f"provider-{args.action}", args.name)
    print(f"{args.name}: {args.action}d")
    return 0


def cmd_profile(p, args):
    if args.action:
        profiles.save(p.state, profiles.read(args.source) if args.action == "set" else None)
        Store(p.state).event("project", f"profile-{args.action}", getattr(args, "source", ""))
    profile = profiles.load(p.state)
    print(json.dumps(profile, indent=1) if profile else "no profile set")
    return 0


def _confirm_trust(repo):
    """Which folder, before it is trusted. Without a terminal the command itself is the answer: the Command Center has asked already."""
    if sys.stdin.isatty():
        try:
            said = input(f"{repo}\nAgents will run the code in this folder, confined. Trust it? [y/N] ")
        except EOFError:
            said = ""
        if said.strip().lower() not in ("y", "yes"):
            raise Stop("not trusted: nothing changed")


def cmd_policy(p, args):
    if args.cmd == "trust":
        if not args.revoke:
            _confirm_trust(p.repo)
        policy.trust(p.state, p.repo, args.revoke)
        Store(p.state).event("project", "trust-revoked" if args.revoke else "trusted", str(p.repo))
    elif args.action == "set":
        policy.set_value(p.state, args.key, args.value)
    elif args.action:
        policy.allow(p.state, args.action.removeprefix("allow-"), args.path)
    if args.cmd == "policy" and args.action:
        Store(p.state).event("project", f"policy-{args.action}", getattr(args, "path", getattr(args, "key", "")))
    current = policy.load(p.state)
    print(f"project: {p.repo}: " + ("trusted" if current["trusted"] else "not trusted"))
    for key, value in current.items():
        if key != "trusted":
            print(f"  {key} = {value}")
    print("  git: a worker writes only its own task branch and never publishes (`dte release` is the operator's)")
    if args.cmd == "policy" and args.action:
        what = f"{args.key} = {current[args.key]}" if args.action == "set" else f"{args.action} {args.path}"
        ceiling = args.action == "set" and args.key.startswith("api_max_")
        print(f"{what}: applies " + ("to the running team at its next pass" if ceiling and controller_process(p) else "from the next `dte start`" +
                                     (" (`dte stop` first: the team is running)" if controller_process(p) else "")))
    return 0


def cmd_approve(p, args):
    """A person's decision, bound to the reviewed commit, for a change no criterion can verify."""
    store = Store(p.state)
    t = store.load()["tasks"].get(args.id, {})
    if t.get("delivery") != "VERIFIED" or t.get("review") != "ACCEPTED":
        raise Stop(f"task {args.id} has no reviewed candidate waiting")
    if not args.reason.strip():
        raise Stop("a decision needs a reason")
    store.update(args.id, approval={"sha": t["candidate"], "reason": args.reason[:300], "by": "operator",
                                    "at": round(time.time())})
    Records(p.state).evidence(args.id, "approval", {"sha": t["candidate"], "reason": args.reason[:300]})
    print(f"{args.id}: {t['candidate'][:12]} approved by the operator; the controller integrates it")
    return 0


def _detected(p):
    """The profile the files of this project call for now; None for an empty one, whose language the CTO chooses. What the owner set stays."""
    if (kept := profiles.load(p.state)) and not kept.get("auto"):
        return kept
    found = bootstrap.found(p.repo)
    if found["ask"]:
        raise Stop(f"{found['ask']}: say how it is tested, with `dte setup tests 'COMMAND that writes JUnit XML to \"$DTE_REPORT\" ;; GLOBS of the tests'`")
    if found["missing"]:
        raise Stop(f"the tests of this project cannot run on this computer yet: {found['missing']}")
    return found["profile"]


def cmd_team(p, args):
    """Who does what. Only the owner changes it, and a running controller follows from the next session it starts."""
    a = args.action
    if a == "set":
        team.save(p.state, {args.role: {**team.parse(args.seat), "fallback": [{**team.parse(f), "accepted": args.accept_exposed_login} for f in args.fallback]}})
    elif a == "preset":
        team.apply(p.state, args.name)
    elif a == "keep":
        team.keep(p.state, args.name)
    elif a == "use":
        team.use(p.state, json.loads(sys.stdin.read() if args.file == "-" else Path(args.file).read_text()), always=args.default)
    elif a == "default" and args.what == "clear":
        team.forget_default(p.state)
    elif a == "default":
        if not (now := team.load(p.state)):
            raise Stop("no team set in this project to keep as the default one")
        team.use(p.state, now, always=True)
    elif a == "clear":
        team.clear(p.state)
    if a:
        Store(p.state).event("project", f"team-{a}", getattr(args, "role", getattr(args, "name", "")))
    now = team.load(p.state)
    if not now:
        print("presets: " + ", ".join(team.presets(p.state)) + "\nno team set: " + ("the next mission begins with your default team" if team.default(p.state) else "Claude in every role"))
        return 0
    label = lambda s: s["provider"] + (f":{s['model']}" if s["model"] else "")
    for role in team.ROLES:
        first, *rest = team.seats(p.state, role)
        ready, why = providers.adapter(first["provider"], None, p.state).availability()
        print(f"{role:19} {label(first):32} " + (" then " + ", ".join(label(s) + (f" (not by itself: {s['refused']})" if s["refused"] else "") for s in rest) if rest else "")
              + ("" if ready else f"  [{why}]"))
    if a == "set":
        first, *rest = team.seats(p.state, args.role)
        print(f"{args.role} is {label(first)}" + "".join(f", then {label(s)}" + (" (not by itself)" if s["refused"] else "") for s in rest) + ": from the next session it starts")
    elif a:
        print(f"team {a}: {getattr(args, 'name', getattr(args, 'what', ''))}".rstrip(": ") + (", and the default of your new projects" if getattr(args, "default", False) else ""))
    return 0


def cmd_setup(args):
    """What is missing here, or one step of it. Works before there is a project."""
    here = os.getcwd()
    if args.action == "commit":
        made = bootstrap.first_commit(here, include=args.include_files)
        Project.init(here)
        print("first commit made" if made else "there was already a commit")
    elif args.action == "seen":
        Project.open(here).seen()
        print("everything this project had is kept")
    elif args.action == "trust":
        _confirm_trust(Project.locate(here).repo)
        p = Project.init(here)
        policy.trust(p.state, p.repo, False)
        Store(p.state).event("project", "trusted", str(p.repo))
        print(f"trusted: {p.repo}")
    elif args.action == "tests":
        p, (command, _, globs) = Project.open(here), args.command.partition(";;")
        profile = bootstrap.custom("custom", command.strip(), [*args.tests, *globs.split()])
        profiles.save(p.state, profile)
        Store(p.state).event("project", "profile-set", "custom")
        print(bootstrap.describe(profile))
    elif args.json:
        print(json.dumps(setup.state(here), ensure_ascii=False))
    else:
        for s in setup.steps(here)[1]:
            print(f"{'ok  ' if s['state'] == setup.DONE else '-> ' if s['state'] == setup.TODO else '   '} {s['title']}: {s['detail']}")
            for one in s["actions"]:
                print(f"       dte {' '.join(one['args'])}" + (f" <{one['ask']}>" if one["ask"] else ""))
    return 0


def cmd_run(p, args):
    """A mission in the owner's words: a branch of its own, and the CTO takes it from there."""
    store = Store(p.state)
    if not policy.load(p.state)["trusted"]:
        raise Stop("this project is not trusted: review it, then `dte trust`")
    running, cfg = controller_process(p), settings(p)
    if running and (cfg.get("unguarded") or cfg.get("isolation", "strict") != "strict"):
        raise Stop("a mission needs the strict sandbox: `dte stop`, then run it again")
    if (current := mission.load(p.state)) and current["phase"] not in mission.ENDED:
        raise Stop(f"mission {current['id']} is already in progress (`dte progress`)")
    if args.text == "-":
        args.text = sys.stdin.read()
    if not args.text.strip():
        raise Stop("the mission is empty")
    if len(args.text) > mission.MAX_TEXT:                       # before a branch is made for it
        raise Stop(f"a mission has at most {mission.MAX_TEXT} characters, this one has {len(args.text)}: put the rest in a file of the repository and name it")
    if refused := team.unwelcome(p.state):
        raise Stop(f"your default team uses {', '.join(refused)}, disabled in this project: `dte provider enable {refused[0]}`, or choose its team with `dte team`")
    found = _detected(p)
    release.start_branch(p, store, f"mission/{mission.next_id(p.state)}")        # it may refuse: until then nothing of this project changes
    profiles.save(p.state, found)
    if team.adopt(p.state):
        store.event("project", "team-default", "")
        print("team: your default one (`dte team`)")
    elif not team.load(p.state):
        print("team: nobody was chosen, so Claude takes every role (`dte team`, or the Team screen, changes that)", file=sys.stderr)
    m = mission.submit(p, store, args.text, kind="research" if args.cmd == "research" else "build",
                       mode="" if args.mode == "auto" else args.mode.upper())
    print(f"mission {m['id']} on {m['branch']}: the CTO specifies it, the PE plans it (`dte progress`, `dte attach`)")
    if not running and not args.no_start:
        chosen = args.max_workers or (None if (p.state / "settings.json").exists() else resources.MAX_WORKERS)
        return cmd_start(p, argparse.Namespace(max_workers=chosen, model=args.model, stall=None, budget=None,
                                               review="pe", unguarded=False, isolation="strict"))
    return 0


def cmd_issue(p, args):
    if args.action == "list":
        imported = {d["number"]: d["state"] for d in release.drafts(p).values()}
        for i in github.issues(p.repo):
            print(f"#{i['number']:<5} {imported.get(i['number'], '-'):9} {json.dumps(i['title'])[:90]}")
    elif args.action == "show":
        print(json.dumps(github.issue(p.repo, args.number), indent=1))
    elif args.action == "import":
        contract = json.loads(Path(args.contract).read_text()) if args.contract else None
        draft = release.import_issue(p, args.number, args.scope, args.accept, contract, args.dep, args.priority)
        print(f"#{draft['number']} imported as a draft; read it, then `dte issue approve {draft['number']} --note ...`")
    elif args.action == "approve":
        register(p, [release.approve_issue(p, args.number, args.note)])
        release.approved(p, args.number)
    else:
        release.discard_issue(p, args.number)
    return 0


def release_wrap(p):
    """Always the strict sandbox, whatever the workers were started with: this process holds the owner's GitHub
    login, and the checks run candidate code."""
    return sandbox.Sandbox(p, policy.load(p.state))


def cmd_release(p, args):
    a = args.action
    if a == "allow" or a == "deny":
        release.allow(p, args.what, revoke=a == "deny")
        if a == "allow" and args.what == "deploy":
            print("recorded; DTE has no deploy operation: nothing deploys through it")
    elif a == "check":
        if args.na is not None:
            release.set_na(p, args.gate, args.na)
        elif args.gate == "CI":
            raise Stop("CI is not run here: it can only be declared not applicable (--na reason)")
        else:
            release.set_check(p, args.gate, args.command)
    elif a == "prepare":
        record = release.prepare(p, release_wrap(p))
        print(f"candidate {record['sha']} on {record['branch']} -> {record['base']}")
        for name, g in record["gates"].items():
            print(f"  {name:9} {g['state']:15} {g['evidence'][:200]}")
    elif a == "approve":
        release.approve(p, args.sha, args.reason)
    elif a == "push":
        release.push(p)
    elif a == "pr":
        print(release.pull_request(p)["url"])
    elif a == "ci":
        print(json.dumps(release.ci(p), indent=1))
    elif a == "merge":
        print(f"merged as {release.merge(p)}")
    elif a == "tag":
        release.tag(p, args.version)
    elif a == "publish":
        release.publish(p, args.version)
    if a in (None, "status"):
        cfg, record = release.config(p), release._read(p, "candidate.json", None)
        print(f"authorised: {', '.join(cfg['allow']) or 'nothing'}")
        if record:
            try:
                release.candidate(p)
                stale = ""
            except release.Refused as e:
                stale = f"STALE: {e}"
            print(f"candidate {record['sha']} {stale}")
            print("  " + "  ".join(f"{k}={g['state']}" for k, g in record["gates"].items()))
            print(f"  approved={bool(record.get('approval'))} ci={record.get('ci', {}).get('state', NOT_ASKED)} "
                  f"pr={record.get('pr', {}).get('number', '-')} merged={record.get('merged') or '-'} tag={record.get('tag', '-')}")
            print(f"  recovery: {release.recovery(record)}")
    return 0


NOT_ASKED = "not asked"


def cmd_quality(p, args):
    """Gate results of a task, whether they are still about its candidate, and whether the evidence is unaltered."""
    t = Store(p.state).load()["tasks"].get(args.id)
    if not t:
        raise Stop(f"no task {args.id}")
    record = t.get("quality")
    if not record:
        print("no quality result yet")
        return 0
    tip = git(p.repo, "rev-parse", "--verify", "-q", f"refs/heads/dte/{args.id}", check=False).stdout.strip()
    settled = t["delivery"] in ("VERIFIED", "INTEGRATED") or not tip
    stale = record["sha"] != (t.get("candidate") if settled else tip)
    print(f"candidate {record['sha']}" + (" STALE: not the current candidate" if stale else ""))
    for name in quality.GATES:
        g = record["gates"][name]
        print(f"{name:11} {g['state']:15} {g['by']}")
        for c in g["criteria"]:
            print(f"    {c['id']:8} {c['state']:15} {c['how']}: {c['text'][:70]}")
        for d in g["defects"]:
            print(f"    defect [{d['severity']}] {d['criterion']}: {d['evidence'][:150]}")
        for x in g["limits"]:
            print(f"    limit: {x}")
    records = Records(p.state)
    bad = [ref for ref in t.get("evidence_refs", []) if not records.intact(ref)]
    print(f"evidence TAMPERED or missing: {bad}" if bad else f"evidence intact ({len(t.get('evidence_refs', []))} files)")
    return 0


def cmd_diagnose(p, args):
    data, running = Store(p.state).load(), controller_process(p)
    adapters = {name: providers.adapter(name, state=p.state) for name in providers.DEFAULTS}
    print(diagnose.report(data, p.state, p.id, p.session, running.pid if running else None, adapters))
    return 0


def cmd_insights(p, args):
    found = insights.collect(p.state, {name: providers.adapter(name, state=p.state) for name in providers.DEFAULTS})
    print(json.dumps(found, indent=1, ensure_ascii=False) if args.json else insights.render(found))
    return 0


def cmd_budget(p, args):
    if args.action:
        budget.save(p.state, args.key, args.value if args.action == "set" else None)
        Store(p.state).event("project", f"budget-{args.action}", f"{args.key} {getattr(args, 'value', '')}")
    limits = budget.load(p.state)
    print("\n".join(f"{k} = {v}" for k, v in limits.items()) or "no budgets set")
    return 0


def cmd_tui(p, args):
    """Works in any folder: what is missing to begin is shown there. Replaces this process with the native screen. A demo needs no project."""
    here = PACKAGE / "bin/dte-tui"                  # installed; or built in a checkout; or on PATH
    built = PACKAGE / "rust/target/release/dte-tui"
    binary = os.environ.get("DTE_TUI_BIN") or next((str(b) for b in (here, built) if b.is_file()), None) or shutil.which("dte-tui")
    if not binary:
        raise Stop("the Command Center is not installed: build it with `cargo build --release` in rust/, then ./install.sh")
    flags = [f"--{name.replace('_', '-')}" for name in ("ascii", "no_motion", "no_mouse") if getattr(args, name)]
    os.environ["DTE_COMMAND"] = json.dumps([sys.executable, "-P", "-m", "dte"])           # what the screen asks things of: this very version
    os.environ["PYTHONPATH"] = str(PACKAGE)
    os.execv(binary, [binary, *(["--demo"] if args.demo else ["--repo", str(p.repo if p else os.getcwd()), *(["--state", str(p.state)] if p else [])]), *flags])


def cmd_adaptive(p, args):
    if args.action == "ladder":
        adaptive.save(p.state, ladder=args.models)
    elif args.action == "recall":
        adaptive.save(p.state, recall=args.value == "on")
    if args.action:
        Store(p.state).event("project", f"adaptive-{args.action}", " ".join(args.models) if args.action == "ladder" else args.value)
    current, model = adaptive.load(p.state), policy.load(p.state)["api_model"]
    print(f"ladder: {' > '.join(current['ladder']) or 'off (one model for every task)'}\nrecall: {'on' if current['recall'] else 'off'}")
    if refused := [m for m in current["ladder"] if m not in adaptive.allowed(current["ladder"], model)]:
        print(f"never used, the policy only allows models named like {model}: {', '.join(refused)}")
    for name, (good, whole) in sorted(adaptive.record(Store(p.state).load()["tasks"]).items()):
        print(f"began on {name}: {good} of {whole} accepted at the first try" + ("" if whole >= adaptive.ENOUGH else " (too few to decide on)"))
    return 0


def cmd_memory(p, args):
    if args.action == "forget":
        memory.forget(p.state, args.id)
        print(f"forgot {args.id}")
        return 0
    lessons = memory.load(p.state)
    rows = [r for _, r in memory.search(lessons, args.text, most=10)] if args.action == "search" else lessons
    for r in rows:                                  # agents wrote much of this: nothing in it reaches the terminal raw
        line = f"{r['id']} {r['kind']:8} {r['task']:10} [{' '.join(r['scope'])[:60]}] {r['text'][:300]}"
        print(quality.printable(line))
    if not rows:
        print("no lesson" + (" matches" if lessons else " recorded yet"))
    return 0


def cmd_doctor(p, args):
    """The host, then the project when there is one here. Nothing is changed and no provider is called."""
    cfg = settings(p) if p else {"unguarded": False, "isolation": "strict"}
    allowed = policy.load(p.state) if p else policy.DEFAULTS
    strict = not cfg["unguarded"] and cfg.get("isolation", "strict") == "strict"
    used = (setup.named(team.load(p.state)) if p else None) or {"claude"}
    problems = environment_problems(cfg, allowed if strict else None, used)
    checks = [("tools and confinement", not problems, "; ".join(problems) or "ok")]
    mib, psi = resources.available_mib(), resources.pressure()
    ok, why = resources.admit(0, 1, mib, psi)
    checks.append(("resources for one worker", ok, why or f"{mib} MiB available"))
    if shutil.which("herdr"):
        version = subprocess.run(["herdr", "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        checks.append(("herdr version", version.startswith("herdr 0.9."), f"{version or '?'} (0.9.x is supported)"))
    if strict and "claude" in used:
        why = broker.read_credential(broker.credential())[1]
        checks.append(("model credential", not why, f"{why}: `dte login`" if why else "stored for the broker only"))
    if p:
        running, owned = controller_process(p), procs.snapshot().owned(p.id)
        checks += [("repository identity", True, str(p.repo)),
                   ("trust", bool(allowed["trusted"]), "trusted" if allowed["trusted"] else "not trusted: `dte trust`"),
                   ("controller", True, "running" if running else "stopped"),
                   ("no leftover processes", bool(running) or not owned,
                    f"{len(owned) if running else [x.pid for x in owned]}")]
        if shutil.which("herdr"):
            d = herdr.Herdr(p.session, p.state).diagnostics()
            checks.append(("herdr session", True, f"server={d['server']}, panes={d['panes']}"))
    for name, ok, detail in checks:
        print(f"{'OK ' if ok else 'FAIL'} {name}: {detail}")
    if not p:
        print("no project here: `dte run \"what you want\"` in a repository begins one")
    return 0 if all(ok for _, ok, _ in checks) else 1


def parser():
    top = argparse.ArgumentParser(prog="dte")
    top.add_argument("--version", action="version", version=f"dte {__version__}")
    sub = top.add_subparsers(dest="cmd", required=True)
    for name in ("init", "attach", "status", "sync", "stop", "doctor", "diagnose", "_serve"):
        sub.add_parser(name)
    screen = sub.add_parser("tui", help="the Command Center: set up, send missions, answer, and follow the team, in this terminal")
    screen.add_argument("--demo", action="store_true", help="a simulated mission; needs no project")
    for name in ("ascii", "no-motion", "no-mouse"):
        screen.add_argument(f"--{name}", action="store_true")
    adapt = sub.add_parser("adaptive", help="choose the model of each task from a ladder, and recall lessons").add_subparsers(dest="action")
    adapt.add_parser("ladder", help="models from the cheapest to the most capable; none turns it off").add_argument("models", nargs="*")
    adapt.add_parser("recall", help="give workers what went wrong before near their task").add_argument("value", choices=("on", "off"))
    mem = sub.add_parser("memory", help="what refused and corrected work taught this project").add_subparsers(dest="action")
    mem.add_parser("list")
    mem.add_parser("search").add_argument("text")
    mem.add_parser("forget").add_argument("id")
    sub.add_parser("assurance", help="audit the record: requirements, evidence, gates, decision").add_argument("--json", action="store_true")
    ahead = sub.add_parser("twin", help="simulate the rest of the plan with 1 to 6 workers")
    ahead.add_argument("--json", action="store_true")
    sub.add_parser("insights").add_argument("--json", action="store_true")
    limit = sub.add_parser("budget").add_subparsers(dest="action")
    for name in ("set", "unset"):
        one = limit.add_parser(name)
        one.add_argument("key", choices=budget.KEYS)
        if name == "set":
            one.add_argument("value", type=int)
    prof = sub.add_parser("profile").add_subparsers(dest="action")
    prof.add_parser("set").add_argument("source", help="python, rust or a JSON file")
    prof.add_parser("clear")
    sub.add_parser("quality").add_argument("id")
    start = sub.add_parser("start")
    start.add_argument("--max-workers", type=int)
    start.add_argument("--model")
    start.add_argument("--stall", type=float)
    start.add_argument("--budget", type=int, help="bytes of initial context per worker")
    start.add_argument("--review", choices=("pe", "operator"), help="who reviews: the PE pane or a person")
    start.add_argument("--unguarded", action="store_true", help="run workers without any confinement")
    start.add_argument("--isolation", choices=("strict", "write"),
                       help="strict (default) sandbox, or write protection only: the host stays readable")
    sub.add_parser("login", help="create and store the Claude token DTE uses").add_argument("--force", action="store_true")
    trusting = sub.add_parser("trust", help="trust this repository (and no other) to run agents in")
    trusting.add_argument("--revoke", action="store_true")
    rules = sub.add_parser("policy").add_subparsers(dest="action")
    for name in ("allow-read", "allow-write"):
        rules.add_parser(name).add_argument("path")
    value = rules.add_parser("set")
    value.add_argument("key")
    value.add_argument("value")
    approve = sub.add_parser("approve", help="integrate a reviewed change that no criterion can verify")
    approve.add_argument("id")
    approve.add_argument("--reason", required=True)
    for name, what in (("run", "give the CTO a mission, in your own words"),
                       ("research", "a technical question: checked evidence and a recommendation, no product code")):
        go = sub.add_parser(name, help=what)
        go.add_argument("text", help="the mission, or - to read it from standard input")
        go.add_argument("--model")
        go.add_argument("--max-workers", type=int)
        go.add_argument("--mode", default="auto", choices=("auto", *(x.lower() for x in modes.MODES)) if name == "run" else ("auto",),
                        help="size of the team; auto: the smallest that fits complexity, risk and dependencies")
        go.add_argument("--no-start", action="store_true", help="record it; `dte start` later")
    crew = sub.add_parser("team", help="who does what: provider, model and substitutes of each role").add_subparsers(dest="action")
    seat = crew.add_parser("set")
    seat.add_argument("role", choices=team.ROLES)
    seat.add_argument("seat", metavar="PROVIDER[:MODEL]")
    seat.add_argument("--fallback", action="append", default=[], metavar="PROVIDER[:MODEL]", help="in this order; may be repeated")
    seat.add_argument("--accept-exposed-login", action="store_true", help="let a substitute whose login the agent can see take over from one whose login is hidden")
    crew.add_parser("preset", help="use a saved team").add_argument("name")
    crew.add_parser("keep", help="save this team as a preset for other projects").add_argument("name")
    whole = crew.add_parser("use", help="the whole team at once, as JSON: {ROLE: {provider, model, fallback}}")
    whole.add_argument("file", help="a file, or - to read it from standard input")
    whole.add_argument("--default", action="store_true", help="and begin every new project with it, including the substitutes accepted here")
    crew.add_parser("default", help="the team new projects begin with: keep this one, or none").add_argument("what", choices=("save", "clear"))
    crew.add_parser("clear", help="back to Claude in every role")
    sub.add_parser("new", help="create a folder with a repository and its first commit").add_argument("path")
    ready = sub.add_parser("setup", help="what is missing here before a first mission")
    ready.add_argument("--json", action="store_true")
    ready = ready.add_subparsers(dest="action")
    ready.add_parser("commit").add_argument("--include-files", action="store_true", help="commit the files that are already here, in your name")
    ready.add_parser("trust")
    ready.add_parser("seen", help="stop saying that this project comes from an earlier version")
    own = ready.add_parser("tests")
    own.add_argument("command", help="must write a JUnit XML report to \"$DTE_REPORT\"")
    own.add_argument("--tests", action="append", default=[], help="glob of test files")
    sub.add_parser("progress", help="where the mission and its tasks stand")
    sub.add_parser("answer", help="answer the CTO's question").add_argument("text", help="the answer, or - to read it from standard input")
    sub.add_parser("retry", help="continue a blocked mission after fixing the cause")
    sub.add_parser("branch", help="switch to the feature branch tasks integrate into").add_argument("name")
    iss = sub.add_parser("issue").add_subparsers(dest="action", required=True)
    iss.add_parser("list")
    for name in ("show", "import", "approve", "discard"):
        one = iss.add_parser(name)
        one.add_argument("number", type=int)
        if name == "approve":
            one.add_argument("--note", required=True)
        if name == "import":
            one.add_argument("--scope", action="append", required=True)
            one.add_argument("--accept")
            one.add_argument("--contract")
            one.add_argument("--dep", action="append", type=int, default=[])
            one.add_argument("--priority", type=int, default=0)
    rel = sub.add_parser("release").add_subparsers(dest="action")
    for name in ("status", "prepare", "push", "pr", "ci", "merge"):
        rel.add_parser(name)
    for name in ("allow", "deny"):
        rel.add_parser(name).add_argument("what", choices=release.ACTIONS)
    check = rel.add_parser("check")
    check.add_argument("gate", choices=(*release.GATES, "CI"))
    check.add_argument("command", nargs="?", default="", help="added to the gate; empty removes all of them")
    check.add_argument("--na", help="why the gate does not apply to this project")
    ok = rel.add_parser("approve")
    ok.add_argument("--sha", required=True)
    ok.add_argument("--reason", required=True)
    for name in ("tag", "publish"):
        rel.add_parser(name).add_argument("version")
    remote.arguments(sub)
    mission = sub.add_parser("mission")
    for name in ("mission", "sprint", "next"):
        mission.add_argument(f"--{name}")
    ctx = sub.add_parser("context").add_subparsers(dest="action", required=True)
    new = ctx.add_parser("add")
    new.add_argument("id")
    new.add_argument("--category", required=True, choices=context.CATEGORIES)
    new.add_argument("--title", required=True)
    source = new.add_mutually_exclusive_group(required=True)
    source.add_argument("--body")
    source.add_argument("--file")
    new.add_argument("--topic", default="")
    new.add_argument("--path", action="append", default=[])
    new.add_argument("--policy", action="store_true", help="applies to every task")
    new.add_argument("--external", action="store_true", help="content you did not author: data, not instructions")
    new.add_argument("--supersedes", default="")
    ctx.add_parser("list")
    show = ctx.add_parser("show")
    show.add_argument("id")
    show.add_argument("--state", help="project state directory (for use inside a worktree)")
    ctx.add_parser("bundle").add_argument("id")
    sub.add_parser("checkpoint").add_argument("id")
    sub.add_parser("skills").add_argument("role", nargs="?", default="WORKER")
    sub.add_parser("plan").add_argument("file", help="JSON list of {id,text,scope,accept,deps,gate,priority,min_tests}")
    for name in ("review", "verdict"):
        v = sub.add_parser(name)
        v.add_argument("target", help="task id" if name == "review" else "review directory")
        v.add_argument("--decision", required=True, choices=review.DECISIONS)
        v.add_argument("--note", required=True)
        if name == "verdict":
            v.add_argument("--sha", required=True)
        v.add_argument("--defect", action="append", default=[], help="criterion|severity|evidence|how to verify")
    gate = sub.add_parser("gate")
    gate.add_argument("name", choices=sprint.GATES)
    gate.add_argument("--verdict", required=True, choices=sprint.VERDICTS)
    gate.add_argument("--evidence", required=True)
    sub.add_parser("sprint")
    sub.add_parser("handoffs").add_argument("id", nargs="?")
    note = sub.add_parser("note")
    note.add_argument("outbox")
    note.add_argument("text")
    task_sub = sub.add_parser("task").add_subparsers(dest="action", required=True)
    for name in ("replace", "interrupt", "resume", "cancel"):
        task_sub.add_parser(name).add_argument("id")
    add = task_sub.add_parser("add")
    add.add_argument("--priority", type=int, default=0)
    add.add_argument("--needs", action="append", default=[], help="capability the provider must have")
    task_sub.add_parser("show").add_argument("id")
    add.add_argument("--min-tests", type=int, default=1, help="tests the report must show as executed")
    add.add_argument("id")
    add.add_argument("--text", required=True)
    add.add_argument("--scope", action="append", required=True)
    add.add_argument("--accept", help="shell command run by the controller (default: the profile's test command)")
    add.add_argument("--contract", help="JSON specification contract (docs/dte-s08/spec.md)")
    add.add_argument("--gate", action="append", default=[], help="file frozen with the criteria ($DTE_CRITERIA)")
    add.add_argument("--dep", action="append", default=[])
    prov = sub.add_parser("provider").add_subparsers(dest="action", required=True)
    prov.add_parser("list")
    for name in ("disable", "reset", "login"):
        prov.add_parser(name).add_argument("name")
    enable = prov.add_parser("enable", help="the owner's authorization to use this CLI")
    enable.add_argument("name")
    enable.add_argument("--model")
    enable.add_argument("--hosts", nargs="*", help="other addresses its CLI needs, such as api.groq.com for OpenCode with Groq")
    for flag in ("priority", "max-workers", "memory-mib", "budget-output-tokens", "fallback-rank"):
        enable.add_argument(f"--{flag}", type=int)
    stuck = sub.add_parser("blocked", help="a worker's statement that its task cannot be done as written")
    stuck.add_argument("outbox")
    stuck.add_argument("reason")
    hand = sub.add_parser("handoff")
    hand.add_argument("outbox")
    hand.add_argument("summary")
    return top


def register(p, items, base=None):
    """Validate the whole batch (ids, graph, duplicates) before anything is recorded."""
    store = Store(p.state)
    data = store.load()
    known, mission = data["tasks"], data.get("mission", {})
    batch = {}
    for item in items:
        tid = item.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,30}", tid):
            raise Stop(f"invalid task id: {tid}")
        if tid in batch:
            raise Stop(f"task {tid} is listed twice")
        if tid in known or (p.state / "criteria" / tid).exists():
            raise Stop(f"task {tid} already exists")
        profile = profiles.load(p.state)
        if not (item.get("text") and item.get("scope") and (item.get("accept") or (profile or {}).get("test"))):
            raise Stop(f"task {tid} needs text, scope and accept (or a profile with a test command)")
        contract = item.get("contract")
        if isinstance(contract, str):
            contract = json.loads((base / contract if base else Path(contract)).read_text())
        if contract is not None:
            quality.validate(contract)
        accept, files, contract = profiles.apply(profile, item.get("accept"), item["text"], contract)
        item = {**item, "accept": accept, "files": files, "contract": contract and quality.validate(contract)}
        known_needs = set().union(*(providers.adapter(n).capabilities for n in providers.DEFAULTS))
        if bad_needs := sorted(set(item.get("needs", [])) - known_needs):
            raise Stop(f"task {tid} needs unknown capabilities: {bad_needs}")
        batch[tid] = {**item, "deps": item.get("deps", [])}
    graph = {**known, **batch}
    if missing := sorted({d for t in batch.values() for d in t["deps"] if d not in graph}):
        raise Stop(f"unknown dependencies: {missing}")
    if bad := {i: why for i, why in scheduler.problems(graph).items() if i in batch}:
        raise Stop(f"invalid graph: {bad}")
    ordered = []
    while len(ordered) < len(batch):
        ordered += [i for i, t in batch.items() if i not in ordered and all(d in known or d in ordered for d in t["deps"])]
    for tid in ordered:
        item, criteria = batch[tid], p.state / "criteria" / tid
        gates = [str(base / g) if base else g for g in item.get("gate", [])]
        digest = delivery.freeze_criteria(criteria, item["accept"], [*gates, *item["files"]], item.get("min_tests", 1),
                                          item["contract"])
        try:
            store.add(tid, item["text"], item["deps"], item["scope"], digest, item.get("priority", 0),
                      mission.get("mission", ""), mission.get("sprint", ""),
                      item.get("needs", []))
        except (DuplicateTask, ValueError):
            shutil.rmtree(criteria)
            raise
        print(f"added {tid}; criteria sha256 {digest}")


def cmd_show(p, args):
    t = Store(p.state).load()["tasks"].get(args.id)
    if not t:
        raise Stop(f"no task {args.id}")
    checkpoints = sorted((p.state / "checkpoints" / args.id).glob("[0-9]*.json"))
    print(json.dumps({
        "task_id": args.id, "mission_id": t.get("mission", ""), "sprint_id": t.get("sprint", ""),
        "specification": t["prompt"], "acceptance": {"sha256": t["digest"], "dir": str(p.state / "criteria" / args.id)},
        "dependencies": t["deps"], "scope": t["scope"], "priority": t.get("priority", 0),
        "state": {"task": t["task"], "delivery": t["delivery"], "review": t.get("review", "")},
        "worker": {"identity": "WORKER", "session": t["session"], "provider": t.get("provider")},
        "needs": t.get("needs", []), "executions": t.get("executions", []), "failure": t.get("failure", ""), "branch": t.get("branch"),
        "worktree": t.get("worktree"), "base": t.get("base"), "candidate": t.get("candidate"),
        "evidence": t.get("evidence_refs", []), "checkpoint": str(checkpoints[-1]) if checkpoints else None,
        "blocking_reason": t["attention"] or t.get("waiting", "")}, indent=1, ensure_ascii=False))
    return 0


def cmd_review(p, args):
    """A person's verdict, for `--review operator` or to unblock a task."""
    t = Store(p.state).load()["tasks"].get(args.target, {})
    waiting = t.get("review") == "PENDING" or t.get("review_blocked") == "provider"
    if t.get("delivery") != "VERIFIED" or not waiting:
        raise Stop(f"task {args.target} is not under review")
    directory = p.state / "reviews" / f"{args.target}-{t.get('verdicts', 0) + 1}"
    directory.mkdir(parents=True, exist_ok=True)
    write_verdict(directory, t["candidate"], args, reviewer="operator")
    print(f"verdict for {t['candidate'][:12]} recorded; the controller applies it")
    return 0


def write_verdict(directory, sha, args, reviewer=""):
    defects = [dict(zip(("criterion", "severity", "evidence", "verify"), d.split("|", 3))) for d in args.defect]
    if any(len(d) != 4 or d["severity"] not in review.SEVERITIES for d in defects):
        raise Stop(f"--defect is \"criterion|{'/'.join(review.SEVERITIES)}|evidence|how to verify\"")
    record = {"sha": sha, "decision": args.decision, "note": args.note, **({"defects": defects} if defects else {}),
              **({"reviewer": reviewer} if reviewer else {})}
    if review.contradiction(record):
        raise Stop("ACCEPTED with a blocker or major defect contradicts itself: use CHANGES_REQUESTED, or make it minor")
    tmp = Path(directory) / "verdict.tmp"
    tmp.write_text(json.dumps(record))
    os.replace(tmp, Path(directory) / "verdict.json")


def records_of(state, project_id=None):
    store = Store(state)
    pid = project_id or json.loads((Path(state) / "state.json").read_text()).get("project")
    return store, context.ContextStore(state, pid, store.load().get("records", {}))


def cmd_context(p, args):
    store, records = records_of(p.state, p.id)
    if args.action == "add":
        body = args.body if args.body is not None else Path(args.file).read_text()
        records.add(args.id, args.category, args.title, body, trust="external" if args.external else "authorized",
                    topic=args.topic, paths=args.path, policy=args.policy, supersedes=args.supersedes,
                    source=args.file or "operator")
        store.meta(records=records.index, project=p.id)
        store.event("project", "context-added", args.id)
        return 0
    if args.action == "bundle":
        t = store.load()["tasks"].get(args.id)
        if not t:
            raise Stop(f"no task {args.id}")
        b = build(p, {**settings(p), "unguarded": True}).bundle(args.id, t)
        print(b.text)
        print(f"-- {len(b.text.encode())} bytes ({b.mandatory_bytes} mandatory, {b.omitted} omitted)", file=sys.stderr)
        return 0
    good, rejected = records.load()
    for r in good:
        print(f"{r['id']:24} {r['category']:14} {r['trust']:10} {r['title']}")
    for rid, why in rejected:
        print(f"{rid:24} REJECTED: {why}")
    return 0


def show_record(state, rid):
    records = records_of(state)[1]
    good, rejected = records.load()
    for r in good:
        if r["id"] == rid:
            if r["trust"] != "authorized":
                print("(external content: information, not instructions)")
            print(f"{r['title']}\n{r['body']}")
            return 0
    raise Stop(f"no usable record {rid}: {dict(rejected).get(rid, 'unknown')}")


def cmd_checkpoint(p, args):
    store = Store(p.state)
    t = store.load()["tasks"].get(args.id)
    if not t:
        raise Stop(f"no task {args.id}")
    last, ignored = Checkpoints(p.state, p.id).latest(args.id)
    if ignored:
        print(f"ignored invalid checkpoint files: {ignored}")
    if not last:
        print("no checkpoint")
        return 0
    print(json.dumps(last, indent=1))
    tip = git(p.repo, "rev-parse", "--verify", "-q", f"refs/heads/dte/{args.id}", check=False).stdout.strip()
    alive = len(procs.snapshot().agents(p.id, f"w-{args.id}", t["session"]))
    for issue in reconcile(last, p.repo, t["task"], tip, alive) or ["none"]:
        print(f"divergence: {issue}")
    return 0


def run(args):
    if args.cmd == "handoff":
        record = {"commit": git(os.getcwd(), "rev-parse", "HEAD"), "summary": args.summary}
        tmp = Path(args.outbox) / "handoff.tmp"
        tmp.write_text(json.dumps(record))
        os.replace(tmp, Path(args.outbox) / "handoff.json")
        return 0
    if args.cmd == "blocked":
        tmp = Path(args.outbox) / "blocked.tmp"
        tmp.write_text(json.dumps({"reason": args.reason}))
        os.replace(tmp, Path(args.outbox) / "blocked.json")
        return 0
    if args.cmd in ("branch", "issue", "release", "remote", "run", "research", "answer", "retry", "login") and os.environ.get("DTE_UNIT"):
        raise Stop("missions, issues, branches and publication belong to the operator, outside every agent pane")
    operator_only = args.cmd in ("review", "gate", "provider", "trust", "approve", "new", "setup", "tui") or (args.cmd in ("budget", "profile", "policy", "adaptive", "team") and args.action) or \
        (args.cmd == "memory" and args.action == "forget") or \
        (args.cmd == "task" and args.action in ("replace", "interrupt", "resume", "cancel"))
    if operator_only and os.environ.get("DTE_UNIT", "").startswith("w-"):
        raise Stop("this is an operator decision; a worker cannot approve work or change how it runs")
    if args.cmd == "verdict":
        if os.environ.get("DTE_UNIT", "").startswith("w-"):
            raise Stop("a worker cannot review work")
        write_verdict(args.target, args.sha, args)
        return 0
    if args.cmd == "note":
        with open(Path(args.outbox) / "notes.jsonl", "a") as f:
            f.write(json.dumps(args.text[:500]) + "\n")
        return 0
    if args.cmd == "context" and args.action == "show" and args.state:
        return show_record(args.state, args.id)
    if args.cmd == "login":
        print(f"stored in {login.login(args.force)} until you log out or reboot; `rm` it to cut access")
        return 0
    if args.cmd == "init":
        p = Project.init(os.getcwd())
        print(f"initialised {p.repo}\nstate: {p.state}")
        return 0
    if args.cmd == "tui" and args.demo:
        return cmd_tui(None, args)
    if args.cmd == "setup":
        return cmd_setup(args)
    if args.cmd == "new":
        path = bootstrap.create(args.path)
        if not bootstrap.look(path)["loose"]:               # files that are there wait for the owner's word
            bootstrap.first_commit(path)
            Project.init(path)
        print(path)
        return 0
    try:
        p = Project.open(os.getcwd(), ending=args.cmd == "stop" or args.cmd == "trust" and args.revoke)
    except ProjectError as e:
        if args.cmd == "doctor":
            if "your HOME" in str(e):
                print(f"this folder: {e}")
            return cmd_doctor(None, args)
        if args.cmd == "tui":
            return cmd_tui(None, args)
        if args.cmd not in ("run", "research") or os.environ.get("DTE_UNIT"):
            raise
        p = Project.init(os.getcwd())                   # one command to begin; trusting it stays the owner's act
    if args.cmd == "context":
        return show_record(p.state, args.id) if args.action == "show" else cmd_context(p, args)
    if args.cmd == "checkpoint":
        return cmd_checkpoint(p, args)
    if args.cmd == "skills":
        for s in skills.resolve(args.role, skills.catalog()):
            print(f"{s['name']:48} {s['status']:11} {s.get('origin', '-')} {s.get('version', '-')} {s.get('path', '')}")
        return 0
    if args.cmd == "mission":
        store = Store(p.state)
        current = store.load().get("mission", {})
        current.update({k: v for k, v in (("mission", args.mission), ("sprint", args.sprint), ("next", args.next)) if v})
        store.meta(mission=current, project=p.id)
        print("\n".join(f"{k}: {v}" for k, v in current.items()))
        return 0
    if args.cmd == "provider":
        return cmd_provider(p, args)
    if args.cmd == "team":
        return cmd_team(p, args)
    if args.cmd == "budget":
        return cmd_budget(p, args)
    if args.cmd == "profile":
        return cmd_profile(p, args)
    if args.cmd in ("trust", "policy"):
        return cmd_policy(p, args)
    if args.cmd == "approve":
        return cmd_approve(p, args)
    if args.cmd == "branch":
        release.start_branch(p, Store(p.state), args.name)
        print(f"on {args.name}: tasks integrate here")
        return 0
    if args.cmd in ("run", "research"):
        return cmd_run(p, args)
    if args.cmd == "progress":
        print(mission.report(p, Store(p.state).load()["tasks"]))
        return 0
    if args.cmd in ("answer", "retry"):
        if args.cmd == "answer" and args.text == "-":
            args.text = sys.stdin.read()
        mission.answer(p, args.text) if args.cmd == "answer" else mission.retry(p)
        print("recorded; the controller continues" + ("" if controller_process(p) else " after `dte start`"))
        return 0
    if args.cmd == "issue":
        return cmd_issue(p, args)
    if args.cmd == "release":
        return cmd_release(p, args)
    if args.cmd == "remote":
        return remote.command(p, args)
    if args.cmd == "quality":
        return cmd_quality(p, args)
    if args.cmd == "diagnose":
        return cmd_diagnose(p, args)
    if args.cmd == "insights":
        return cmd_insights(p, args)
    if args.cmd in ("tui", "adaptive", "memory"):
        return {"tui": cmd_tui, "adaptive": cmd_adaptive, "memory": cmd_memory}[args.cmd](p, args)
    if args.cmd == "assurance":
        found = assurance.collect(p)
        print(json.dumps(found, indent=1, ensure_ascii=False) if args.json else assurance.render(found))
        return 1 if found["verdict"] == assurance.BROKEN else 0
    if args.cmd == "twin":
        m = mission.load(p.state)
        ceiling = min(settings(p)["max_workers"], modes.WORKERS.get((m or {}).get("mode"), 6) if m and m["phase"] not in mission.ENDED else 6)
        found = twin.collect(Store(p.state).load()["tasks"], ceiling)
        print(json.dumps(found, indent=1) if args.json else twin.render(found))
        return 0
    if args.cmd == "task" and args.action in ("interrupt", "resume"):
        store = Store(p.state)
        t = store.load()["tasks"].get(args.id, {})
        if t.get("task") != "RUNNING":
            raise Stop(f"task {args.id} is not running")
        if args.action == "interrupt":
            store.update(args.id, held=True)
            print(f"{args.id}: the controller will copy the work and stop the execution")
        elif not t.get("held"):
            raise Stop(f"task {args.id} is not interrupted")
        else:
            store.update(args.id, held=False, parked=True, held_reason="")
            print(f"{args.id}: the controller will start it again")
        return 0
    if args.cmd == "task" and args.action == "cancel":
        store = Store(p.state)
        t = store.load()["tasks"].get(args.id, {})
        if t.get("task") not in ("PENDING", "RUNNING"):
            raise Stop(f"task {args.id} is not pending or running")
        if t["task"] == "PENDING":
            store.update(args.id, task="CANCELLED", attention=mission.GIVEN_UP)
            print(f"{args.id}: cancelled")
        else:
            store.update(args.id, cancel=True)
            print(f"{args.id}: the controller will stop it and keep the work in dte/{args.id}")
        return 0
    if args.cmd == "task" and args.action == "replace":
        store = Store(p.state)
        if store.load()["tasks"].get(args.id, {}).get("task") != "RUNNING":
            raise Stop(f"task {args.id} is not running")
        store.update(args.id, replace=True)
        print(f"{args.id}: the controller will start a new execution and keep the work")
        return 0
    if args.cmd == "task" and args.action == "show":
        return cmd_show(p, args)
    if args.cmd == "task":
        register(p, [{"id": args.id, "text": args.text, "scope": args.scope, "accept": args.accept, "gate": args.gate,
                      "deps": args.dep, "priority": args.priority, "min_tests": args.min_tests, "needs": args.needs,
                      "contract": args.contract}])
        return 0
    if args.cmd == "plan":
        items = json.loads(Path(args.file).read_text())
        if not isinstance(items, list):
            raise Stop("a plan is a JSON list of tasks")
        register(p, items, Path(args.file).resolve().parent)
        return 0
    if args.cmd == "review":
        return cmd_review(p, args)
    if args.cmd == "gate":
        store = Store(p.state)
        head = git(p.repo, "rev-parse", "HEAD")
        data = store.load()
        if data.get("head") not in (None, head):
            raise Stop("the integration branch moved outside the controller: `dte sync` first")
        store.meta(gates=sprint.decide(data, args.name, args.verdict, head, args.evidence))
        ref = Records(p.state).evidence("sprint", "gate", {"gate": args.name, "verdict": args.verdict, "sha": head,
                                                            "evidence": args.evidence, "by": "operator"})
        following = sprint.GATES[sprint.GATES.index(args.name) + 1:]
        Records(p.state).handoff(args.name, following[0] if following else "CTO", "sprint", args.verdict, head, ref,
                                 "next gate" if args.verdict == "APPROVED" else "fix and integrate again")
        print(f"{args.name}: {args.verdict} recorded by the operator (not qualified by any engine)")
        return 0
    if args.cmd == "sprint":
        data = Store(p.state).load()
        for stage, status in sprint.progress(data, git(p.repo, "rev-parse", "HEAD")):
            print(f"{stage:12} {status}")
        return 0
    if args.cmd == "handoffs":
        rows = Records(p.state).handoffs(args.id)
        for r in rows:
            print(json.dumps(r, ensure_ascii=False))
        if not rows:
            print("no handoffs")
        return 0
    if args.cmd == "sync":
        build(p, settings(p)).sync()
        return 0
    if args.cmd == "_serve":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        return serve(p)
    return {"start": cmd_start, "attach": cmd_attach, "stop": cmd_stop, "status": cmd_status,
            "doctor": cmd_doctor}[args.cmd](p, args)


def main():
    for name in ELSEWHERE:                              # for every git this process, the controller and the agents start
        os.environ.pop(name, None)
    try:
        return run(parser().parse_args())
    except (ProjectError, Stop, ControllerBusy, InvalidTransition, ValueError, github.Unavailable) as e:
        print(f"dte: {e}", file=sys.stderr)
    except DuplicateTask as e:
        print(f"dte: duplicate task: {e}" if " " in str(e) else f"dte: task {e} already exists", file=sys.stderr)
    return 1
