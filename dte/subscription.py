"""Whether a provider works on a plan the owner already pays, how much of it is left and when it renews. Asked of each official CLI, outside
every sandbox, with questions that use no model. What cannot be assured is refused, in words: an API key, prepaid credits, a limit that is
used up. Sources, and what is a guarantee and what is not: docs/guide/providers.md. Nothing here keeps a token, an e-mail or an account id."""
import contextlib, json, os, re, select, shutil, subprocess, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import broker, providers
from .project import base
from .store import atomic, read_regular

FULL = 95.0                                 # percent of a window after which nothing new begins: what is under way still has to fit
FRESH, OLD = 120, 900                       # seconds a reading serves as it is; and at the most, while another is being made
PAID = ("ANTHROPIC_", "CLAUDE_CODE_", "OPENAI_", "CODEX_", "GEMINI_", "GOOGLE_", "AGY_ADC", "KIMI_", "MOONSHOT_")      # of an API account: never given to what is asked here
CODEX_ASKS = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "dte", "title": "dte", "version": "3"}}}, {"method": "initialized"},
              {"id": 2, "method": "account/read", "params": {"refreshToken": False}},
              {"id": 3, "method": "account/rateLimits/read", "params": {"excludeResetCreditDetails": True}}]
WINDOWS = {300: "5h", 10080: "weekly"}
_asking, _lock = set(), threading.Lock()


def _env():
    return {**{k: v for k, v in os.environ.items() if not k.startswith(PAID)}, "AGY_CLI_DISABLE_AUTO_UPDATE": "true"}


def _run(command, timeout=8, env=None):
    """(exit code or None, what it printed). Its words may name the account: they are read here and go nowhere."""
    try:
        r = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env or _env())
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.TimeoutExpired):
        return None, ""


def _account(kind, plan="", why="", signed=True):
    """kind: subscription | api | credits | none (nobody signed in) | unknown."""
    return {"kind": kind, "plan": re.sub(r"[^\w .+-]", "", str(plan or ""))[:30], "why": why, "signed": signed}


def _claude():
    code, said = _run([os.environ.get("DTE_CLAUDE_BIN", "claude"), "auth", "status"])
    try:
        d = json.loads(said[said.index("{"):said.rindex("}") + 1])
    except ValueError:
        return _account("unknown", why="Claude Code did not say which account it uses")
    if not d.get("loggedIn"):
        return _account("none", signed=False)
    if d.get("authMethod") == "claude.ai" and d.get("apiProvider") == "firstParty" and d.get("subscriptionType") and not d.get("apiKeySource"):
        return _account("subscription", d["subscriptionType"])
    return _account("api", why="Claude Code is signed in with an API account, not with a Claude plan")


def _codex():
    code, said = _run(["codex", "login", "status"])
    if "Logged in using ChatGPT" in said:
        return _account("subscription")
    if "API key" in said:
        return _account("api", why="Codex is signed in with an API key, which is billed by use. Run `codex login` and choose ChatGPT")
    return _account("none", signed=False) if code else _account("unknown", why="Codex did not say how it is signed in")


def _agy():
    code, _ = _run(["agy", "login", "--status"])
    if code is None:
        return _account("unknown", why="Antigravity did not say whether it is signed in")
    return _account("subscription") if code == 0 else _account("none", signed=False)


def _toml(path):
    import tomllib
    try:
        return tomllib.loads((read_regular(path) or b"").decode())
    except (ValueError, OSError):
        return {}


def _kimi():
    home = Path.home() / ".kimi-code"
    if not any(f.is_file() and f.stat().st_size for f in home.glob("credentials/*.json")):
        return _account("none", signed=False)
    plan = (_toml(home / "config.toml").get("providers") or {}).get("managed:kimi-code")
    if isinstance(plan, dict) and plan.get("oauth") and not plan.get("api_key"):
        return _account("subscription")
    return _account("api", why="Kimi Code is not signed in with a Kimi plan")


def _opencode():
    try:
        kept = json.loads(read_regular(Path.home() / ".local/share/opencode/auth.json") or b"{}")
        names = {str(k): str(v.get("type")) for k, v in kept.items()}            # the kind of each entry, never its key
    except (OSError, ValueError, AttributeError):
        return _account("unknown", why="the sign-ins of OpenCode could not be read")
    if not names:
        return _account("none", why="OpenCode has no sign-in to a plan", signed=False)
    shown = ", ".join(f"{re.sub(r'[^a-zA-Z0-9-]', '', n)[:20]} ({'plan' if t == 'oauth' or n == 'opencode-go' else 'API key'})" for n, t in sorted(names.items())[:4])
    return _account("credits" if any(t == "oauth" or n == "opencode-go" for n, t in names.items()) else "api", why=f"its sign-ins here: {shown}")


def _kilo():
    return _account("credits" if any((Path.home() / ".local/share/kilo-uts").glob("*keyring*")) else "none")


ASK = {"claude": _claude, "codex": _codex, "agy": _agy, "kimi": _kimi, "opencode": _opencode, "kilo": _kilo}
# why a provider is never used in this mode, whatever its account
NEVER = {"opencode": "OpenCode charges by API key or may spend a balance it does not show here, so DTE cannot assure that only a plan is used",
         "kilo": "Kilo Code works with prepaid credits, not with a plan, and its automatic top-up cannot be switched off from here"}


# ---- kept readings: one file for each provider, shared by the projects of this computer
def _file(name, what):
    return base() / f"{what}-{name}.json"


def _kept(name, what):
    try:
        found = json.loads(read_regular(_file(name, what)) or b"")
        return found if isinstance(found, dict) and isinstance(found.get("at"), (int, float)) and found["at"] <= time.time() + 60 else None
    except (OSError, ValueError):
        return None


def _keep(name, what, value):
    with contextlib.suppress(OSError):
        base().mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic(_file(name, what), value)
    return value


def account(name):
    """Which account the CLI of this computer uses. Somebody signed in is believed for two minutes; nobody signed in is asked again at once."""
    if (kept := _kept(name, "account")) and kept.get("signed") and time.time() - kept["at"] < FRESH:
        return kept
    return _keep(name, "account", {**ASK[name](), "at": round(time.time())}) if name in ASK else _account("none", signed=False)


def accounts(names):
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(names, pool.map(account, names)))


# ---- how much is left
def _window(name, used, resets):
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    return {"name": str(name)[:30], "used_percent": round(float(used), 1), "resets_at": float(resets) if number(resets) and resets > 0 else None} if number(used) and 0 <= used <= 1000 else None


def _codex_quota(state=None):
    """`codex app-server`, the interface of its own editors: who is signed in and how much is left. Without the address that renews a sign-in,
    with the login file read-only and in a home that is thrown away: looking must never end the owner's own session."""
    login = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    if not login.is_file():
        return {"ok": False, "why": "not signed in"}
    with tempfile.TemporaryDirectory(prefix="dte-codex-") as own:
        (Path(own) / "hosts").write_text("127.0.0.1 localhost\n127.0.0.1 auth.openai.com\n")
        (Path(own) / "home").mkdir()
        (Path(own) / "home/auth.json").touch()
        command = ["bwrap", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--bind", own, own, "--ro-bind", str(login), f"{own}/home/auth.json",
                   "--ro-bind", f"{own}/hosts", "/etc/hosts", "--setenv", "CODEX_HOME", f"{own}/home", "--setenv", "TMPDIR", own, "--chdir", own, "--", "codex", "app-server"]
        found = _talk(command, CODEX_ASKS, {2, 3})
    who, left = (found.get(2) or {}).get("account") or {}, found.get(3) or {}
    if who.get("type") not in (None, "chatgpt"):
        return {"ok": False, "why": "Codex is signed in with an API key, which is billed by use"}
    limits = left.get("rateLimits")
    if who.get("type") != "chatgpt" or not isinstance(limits, dict):
        return {"ok": False, "why": "Codex did not say how much of its plan is left; open `codex` once if its sign-in is old"}
    credits = limits.get("credits") if isinstance(limits.get("credits"), dict) else {}
    spare = credits.get("hasCredits") is not False or credits.get("unlimited") is not False
    windows = [w for key in ("primary", "secondary") if isinstance(x := limits.get(key), dict)
               if (w := _window(WINDOWS.get(x.get("windowDurationMins"), f"{x.get('windowDurationMins')} min"), x.get("usedPercent"), x.get("resetsAt")))]
    why = ("this ChatGPT account has credits, which Codex spends by itself when the plan's limit is reached" if spare else
           "the limit of the plan is reached" if left.get("ordinaryUsageAllowed") is not True or limits.get("spendControlReached") is True else "")
    return {"ok": not why, "why": why, "plan": _account("", limits.get("planType"))["plan"], "windows": windows, "credits": spare}


def _talk(command, asks, wanted, timeout=12):
    """Questions and answers, a JSON line each, until every wanted one is there."""
    out, end, rest = {}, time.monotonic() + timeout, b""
    try:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_env())
    except OSError:
        return out
    try:
        child.stdin.write(b"".join(json.dumps(a).encode() + b"\n" for a in asks))
        child.stdin.flush()
        while not wanted <= set(out) and (left := end - time.monotonic()) > 0 and len(rest) < 1 << 20:
            if not select.select([child.stdout], [], [], left)[0] or not (chunk := os.read(child.stdout.fileno(), 65536)):
                break
            *lines, rest = (rest + chunk).split(b"\n")
            for line in lines:
                with contextlib.suppress(ValueError):
                    said = json.loads(line)
                    if isinstance(said, dict) and isinstance(said.get("id"), int) and ("result" in said or "error" in said):
                        out[said["id"]] = said.get("result") if isinstance(said.get("result"), dict) else {}
    except OSError:
        pass
    finally:
        child.kill()
        child.wait()
        child.stdin.close(), child.stdout.close()
    return out


def _agy_quota(state=None):
    """`agy usage --json` with the sign-in made for DTE, which is the one its agents use."""
    command = ["agy", "usage", "--json"]
    if state and providers.login(state, "agy"):
        from . import setup                                        # it reads this module too
        command = setup.boxed(providers.logins(state, "agy"), Path.home().resolve(), command)
    code, said = _run(command, 15)
    try:
        d = json.loads(said[said.index("{"):said.rindex("}") + 1])
        groups = d["command"]["data"]["groups"]
    except (ValueError, KeyError, TypeError):
        return {"ok": False, "why": "Antigravity did not say how much of its plan is left"}
    windows = []
    for g in groups if isinstance(groups, list) else ():
        for b in (g.get("buckets") or ()) if isinstance(g, dict) else ():
            if isinstance(b, dict) and isinstance(b.get("remaining_fraction"), (int, float)):
                windows.append(_window(str(b.get("id") or g.get("name") or "").replace("-", " "), (1 - b["remaining_fraction"]) * 100, _epoch(b.get("reset_time"))))
    windows = [w for w in windows if w]
    if not windows:                                                # a pay-as-you-go account shows no such limits
        return {"ok": False, "why": "Antigravity showed no plan limits for this account, so it may be billed by use"}
    return {"ok": True, "why": "", "plan": "", "windows": windows}


def _epoch(stamp):
    from .failure import epoch
    return float(stamp) if isinstance(stamp, (int, float)) else epoch(stamp) or None


def _claude_quota(state=None):
    """What the API last said to the controller of any project here: it is one account. Claude Code has no command that tells it."""
    newest, mine = None, broker.which(broker.credential())
    for f in base().glob("*/api-limits.json"):
        with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
            d = json.loads(read_regular(f) or b"")
            if d.get("login", mine) == mine and (newest is None or d["at"] > newest["at"]):
                newest = d
    return {"ok": True, "why": "", "plan": "", "windows": broker.windows(newest["headers"], newest["at"]) if newest else [], **({"at": newest["at"]} if newest else {})}


def models(name):
    """The models this account is offered, when its CLI or its settings say so without being run on anything; asked once a day."""
    if (kept := _kept(name, "models")) and time.time() - kept["at"] < 86400:
        return kept["names"]
    names = []
    if name == "agy" and shutil.which("agy"):
        names = [line.split("\t")[0].strip() for line in _run(["agy", "models"], 15)[1].splitlines() if "\t" in line]
    elif name == "kimi":
        names = [m for m in _toml(Path.home() / ".kimi-code/config.toml").get("models") or {} if str(m).startswith("kimi-code/")]
    names = [n for n in names if re.fullmatch(r"[A-Za-z0-9][\w./-]{0,60}", n) and "orchestrator" not in n][:30]
    return _keep(name, "models", {"names": names, "at": round(time.time())})["names"] if names else []


QUOTA = {"codex": _codex_quota, "agy": _agy_quota, "claude": _claude_quota}


def quota(name, state=None, wait=True, fresh=False):
    """{"ok", "why", "plan", "windows": [{"name", "used_percent", "resets_at"}], "at"}; {} when this provider has no way to say it.
    `wait` False: the last reading, while a new one is made behind. `fresh`: whatever was read before no longer holds."""
    if name not in QUOTA:
        return {}
    if name == "claude":
        return _claude_quota()
    kept, now = _kept(name, "quota"), time.time()
    renewed = kept and any(w["resets_at"] and kept["at"] < w["resets_at"] <= now for w in kept.get("windows", ()))
    if kept and not renewed and not fresh and now - kept["at"] < FRESH:
        return kept
    def ask():
        return _keep(name, "quota", {**QUOTA[name](state), "at": round(time.time())})
    if wait or fresh or not kept or renewed or now - kept["at"] > OLD:
        return ask()
    with _lock:
        if name in _asking:
            return kept
        _asking.add(name)
    def behind():
        try:
            ask()
        finally:
            with _lock:
                _asking.discard(name)
    threading.Thread(target=behind, daemon=True).start()
    return kept


def _counted(windows, model):
    """The windows this model uses up. Antigravity counts its Gemini models apart from the others."""
    other = "gemini" if model and not model.startswith("gemini") else "3p"
    return [w for w in windows if not w["name"].startswith(other)]


def full(windows, model=""):
    """The first window without room for more work, or None."""
    return next((w for w in _counted(windows, model) if w["used_percent"] >= FULL and not (w["resets_at"] and w["resets_at"] <= time.time())), None)


def when(at):
    return time.strftime("%H:%M" if at - time.time() < 86400 else "%d/%m %H:%M", time.localtime(at)) if at else "at a time it does not say"


def refusal(name, state=None, model="", wait=False):
    """Why this provider may not begin work on a plan now, or "". Claude's own refusals are made request by request (broker.py)."""
    if name in NEVER:
        return NEVER[name]
    if name not in ("codex", "agy"):
        return ""
    q = quota(name, state, wait)
    if not q["ok"]:
        return q["why"]
    w = full(q["windows"], model or "")
    return f"{w['used_percent']:g}% of its {w['name']} limit is used; it renews {when(w['resets_at'])}" if w else ""


def reopened(name, state, since, model=""):
    """Has the provider said, in a reading made well after it stopped at `since`, that there is room again? Claude: is it another login by now?"""
    if name not in ("codex", "agy"):
        return False
    q = quota(name, state, wait=False)
    return q["at"] > since + 60 and not refusal(name, state, model)


def renews(name, state=None, model="", fresh=False):
    """When the window that stops this provider opens again, or None when nobody said."""
    limit = broker.PLAN_FULL if name == "claude" else FULL                      # Claude works until the broker says stop
    full_ones = [w["resets_at"] for w in _counted(quota(name, state, wait=False, fresh=fresh).get("windows", ()), model or "") if w["used_percent"] >= limit and w["resets_at"]]
    return max((t for t in full_ones if t > time.time()), default=None)
