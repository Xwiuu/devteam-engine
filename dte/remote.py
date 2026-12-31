"""One check command, on one commit, on another machine over the owner's own ssh. The operator asks for each run; no
gate, scheduler or agent uses it. Nothing is installed there and no key is read here. A lost connection is never a
verdict on the code. See docs/dte-s13/spec.md; the other side is dte/remote_side.py."""
import base64, contextlib, hashlib, ipaddress, json, os, re, secrets, selectors, signal, subprocess, tempfile
import threading, time, unicodedata
from pathlib import Path

from . import policy
from .gitio import git, ENV
from .quality import PASS, FAIL, BLOCKED
from .records import Records
from .remote_side import KEEP, PREPARE
from .store import atomic

SIDE = Path(__file__).with_name("remote_side.py")
EXITS = {PASS: 0, FAIL: 1, BLOCKED: 3}
# Constant: the program, the request and the files all travel on stdin, so no shell ever parses anything of ours.
BOOT = "python3 -I -c 'import sys; i = sys.stdin.buffer; exec(i.read(int(i.readline())))'"
# On the command line these win over the owner's ssh config. A shared master connection would carry its own options.
OPTIONS = ("BatchMode=yes", "StrictHostKeyChecking=yes", "VerifyHostKeyDNS=no", "UpdateHostKeys=no", "ForwardAgent=no",
           "ForwardX11=no", "ClearAllForwardings=yes", "GSSAPIDelegateCredentials=no", "Tunnel=no",
           "PermitLocalCommand=no", "ControlMaster=no", "ControlPath=none", "RemoteCommand=none", "RequestTTY=no",
           "ForkAfterAuthentication=no", "StdinNull=no", "ConnectTimeout=10", "ServerAliveInterval=15",
           "ServerAliveCountMax=3", "LogLevel=ERROR")
LOST = ((re.compile(r"REMOTE HOST IDENTIFICATION HAS CHANGED"), "HOST_KEY_CHANGED"),
        (re.compile(r"host key is known|Host key verification failed"), "HOST_KEY_UNKNOWN"),
        (re.compile(r"Permission denied \(|Too many authentication failures|No supported authentication"), "AUTH"))
HELP = {"HOST_KEY_UNKNOWN": "connect once with ssh yourself and compare the fingerprint",
        "HOST_KEY_CHANGED": "the key is not the one you accepted: find out why before anything else",
        "AUTH": "ssh must enter without a prompt: a key in your agent or ssh config",
        "NO_CONFINEMENT": "bubblewrap is there but may not create namespaces (AppArmor or sysctl on that machine)"}


class Refused(ValueError):
    pass


# ---- the list
def load(p):
    try:
        return json.loads((p.state / "remotes.json").read_text())
    except FileNotFoundError:
        return {}


def valid(destination, port=None):
    """What ssh accepts as [user@]host: an alias, a name (MagicDNS too), IPv4 or IPv6. Never an option or a URL."""
    user, at, host = destination.rpartition("@")
    named = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", host)
    if not named:
        try:
            named = "%" not in host and ipaddress.IPv6Address(host)
        except ValueError:
            pass
    if not named or (at and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}", user)):
        raise Refused("a destination is [user@]host or an alias of your ssh config")
    if port is not None and not (type(port) is int and 1 <= port <= 65535):
        raise Refused("a port is between 1 and 65535")


def add(p, name, destination, port=None):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,30}", name):
        raise Refused(f"invalid remote name: {clean(name)}")
    valid(destination, port)
    known = load(p)
    if name in known:
        raise Refused(f"{name} already exists: `dte remote remove {name}` first")
    atomic(p.state / "remotes.json", {**known, name: {"destination": destination, "port": port}})


def get(p, name):
    known = load(p)
    if name not in known:
        raise Refused(f"no remote {clean(name)}: `dte remote list`")
    valid(known[name]["destination"], known[name]["port"])
    return known[name]


def remove(p, name):
    known = load(p)
    if name not in known:
        raise Refused(f"no remote {clean(name)}")
    atomic(p.state / "remotes.json", {k: v for k, v in known.items() if k != name})


# ---- the connection
def clean(text):
    """Text from the other machine, safe on a terminal: no colours, escapes, control or invisible characters."""
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))


def argv(remote):
    config = os.environ.get("DTE_SSH_CONFIG")               # another ssh config file, instead of the owner's
    return ["ssh", *(["-F", config] if config else []), "-T", "-a", "-x", *[x for o in OPTIONS for x in ("-o", o)],
            *(["-p", str(remote["port"])] if remote["port"] else []), "--", remote["destination"], BOOT]


def _feed(pipe, head, payload):
    """Leaves the pipe open: its end is how the other side knows we are gone."""
    side = SIDE.read_bytes()
    with contextlib.suppress(OSError, ValueError):          # it may answer, or die, before reading everything
        pipe.write(b"%d\n" % len(side) + side + json.dumps(head).encode() + b"\n")
        while payload and (chunk := payload.read(1 << 20)):
            pipe.write(chunk)
        pipe.flush()


def talk(remote, head, payload=None, seconds=60):
    """(answer, "", "") or (None, state, detail). Only a complete answer over a connection that ended well counts."""
    nonce, end, kept = secrets.token_hex(16), time.monotonic() + seconds, {"out": b"", "err": b""}
    try:
        ssh = subprocess.Popen(argv(remote), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True, env={**os.environ, "LC_ALL": "C"})
    except OSError as e:
        return None, "UNREACHABLE", f"ssh did not start: {e}"
    feeding = threading.Thread(target=_feed, args=(ssh.stdin, {**head, "nonce": nonce}, payload), daemon=True)
    try:
        feeding.start()
        with selectors.DefaultSelector() as waiting:
            waiting.register(ssh.stdout, selectors.EVENT_READ, "out")
            waiting.register(ssh.stderr, selectors.EVENT_READ, "err")
            while waiting.get_map() and (left := end - time.monotonic()) > 0:
                for key, _ in waiting.select(left):
                    chunk = os.read(key.fd, 65536)
                    kept[key.data] = (kept[key.data] + chunk)[-8 * KEEP:]       # the answer and ssh's reason come last
                    if not chunk:
                        waiting.unregister(key.fileobj)
        code = ssh.wait(max(0.1, end - time.monotonic()))
    except subprocess.TimeoutExpired:
        return None, "UNREACHABLE", f"no answer in {seconds}s"
    finally:
        with contextlib.suppress(ProcessLookupError):       # and a ProxyCommand of its own, if any
            os.killpg(ssh.pid, signal.SIGKILL)
        ssh.wait()
        feeding.join(5)
        for pipe in (ssh.stdin, ssh.stdout, ssh.stderr):
            with contextlib.suppress(OSError):
                pipe.close()
    said = clean(kept["err"].decode(errors="replace")).strip()
    lost = next((state for pattern, state in LOST if pattern.search(said)), "UNREACHABLE")
    said = said[-400:]
    if code == 255:
        return None, lost, said
    lines = [x for x in kept["out"].split(b"\n") if x.startswith(nonce.encode() + b" ")]
    try:
        answer = json.loads(lines[-1].split(b" ", 1)[1]) if code == 0 and lines else None
    except ValueError:
        answer = None
    if isinstance(answer, dict):
        return answer, "", ""
    if code == 127:
        return None, "MISSING_TOOLS", f"python3 is missing there: {said}"
    return None, "NO_ANSWER", f"the remote side ended (exit {code}) without a complete answer: {said}"


def check(p, name):
    """(state, facts, detail)."""
    answer, state, detail = talk(get(p, name), {"op": "probe"})
    if answer is None:
        return state, {}, detail
    tools = answer.get("tools")
    if not isinstance(tools, dict):
        return "NO_ANSWER", {}, clean(str(answer.get("error")))[:400]
    missing = [t for t in ("bwrap", "tar") if not tools.get(t)]     # git is reported, not needed: files arrive as tar
    state = "MISSING_TOOLS" if missing else "READY" if answer.get("confined") is True else "NO_CONFINEMENT"
    return state, answer, ", ".join(missing) or clean(str(answer.get("why", "")))[:400]


# ---- one command
@contextlib.contextmanager
def files_of(repo, sha):
    """The commit as a tar. A bare stand-in repository, so that no `export-ignore` hides a file from the check and
    no filter of the repository's config runs."""
    with tempfile.TemporaryDirectory(prefix="dte-") as bare, tempfile.TemporaryFile() as tar:
        kind = git(repo, "rev-parse", "--show-object-format")
        git(repo, "init", "-q", "--bare", "--template=", f"--object-format={kind}", bare)
        common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        for path, text in (("objects/info/alternates", f"{common}/objects\n"),
                           ("info/attributes", "* -export-ignore -export-subst\n")):
            (Path(bare) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(bare) / path).write_text(text)
        made = subprocess.run(["git", "--git-dir", bare, "archive", "--format=tar", sha], stdout=tar,
                              stderr=subprocess.PIPE, env={**os.environ, **ENV})
        if made.returncode:
            raise Refused(f"cannot archive {sha[:12]}: {made.stderr.decode(errors='replace')[-200:]}")
        size = tar.tell()
        tar.seek(0)
        digest = hashlib.file_digest(tar, "sha256").hexdigest()
        tar.seek(0)
        yield tar, size, digest


def _verdict(answer, why):
    """A command that ran to its end is PASS or FAIL. Everything else says nothing about the code."""
    code = answer.get("exit")
    if why or answer.get("error") or answer.get("why") or type(code) is not int:
        return BLOCKED, why or str(answer.get("error") or answer.get("why") or "no exit code")
    if code in (126, 127):
        return BLOCKED, f"the command could not run there (exit {code})"
    return (FAIL if code else PASS), f"exit {code}"


def execute(p, name, command, ref="HEAD", timeout=900):
    if not policy.load(p.state)["trusted"]:
        raise Refused("this project is not trusted: read it, then `dte trust`")
    if not command.strip():
        raise Refused("a command is required")
    if not 1 <= timeout <= 86400:
        raise Refused("a timeout is between 1 and 86400 seconds")
    remote = get(p, name)
    sha = git(p.repo, "rev-parse", "--verify", "-q", "--end-of-options", f"{ref}^{{commit}}",
              check=False).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", sha):
        raise Refused(f"no commit {clean(ref)}")
    with files_of(p.repo, sha) as (tar, size, digest):
        head = {"op": "exec", "command": command, "timeout": timeout, "size": size, "sha256": digest}
        answer, lost, detail = talk(remote, head, tar, timeout + PREPARE + 60)
    answer = answer or {}
    state, why = _verdict(answer, f"{lost}: {detail}" if lost else "")
    try:
        output = clean(base64.b64decode(answer.get("output", "")).decode(errors="replace"))[-KEEP:]
    except (ValueError, TypeError):
        state, why, output = BLOCKED, "the answer is damaged", ""
    record = {"remote": name, **remote, "sha": sha, "command": command, "timeout": timeout, "state": state,
              "why": clean(why)[:600], "exit": answer.get("exit") if type(answer.get("exit")) is int else None,
              "output": output, "output_bytes": answer.get("size") if type(answer.get("size")) is int else None,
              "cleaned": answer.get("cleaned") is True, "at": round(time.time(), 1)}
    return record, Records(p.state).evidence("remote", "remote-exec", record)


# ---- commands
def arguments(sub):
    top = sub.add_parser("remote", help="run a check on another machine over ssh")
    top = top.add_subparsers(dest="action", required=True)
    top.add_parser("list")
    new = top.add_parser("add", help="name an ssh destination; `exec` will send committed files there")
    new.add_argument("name")
    new.add_argument("destination", help="[user@]host or an alias of your ssh config")
    new.add_argument("--port", type=int)
    for action in ("remove", "check"):
        top.add_parser(action).add_argument("name")
    one = top.add_parser("exec", help="exit status: 0 PASS, 1 FAIL (or refused), 3 BLOCKED")
    one.add_argument("name")
    one.add_argument("command")
    one.add_argument("--sha", default="HEAD")
    one.add_argument("--timeout", type=int, default=900, help="seconds")


def command(p, args):
    if args.action == "list":
        for name, r in load(p).items():
            print(f"{name:16} {r['destination']}" + (f" port {r['port']}" if r["port"] else ""))
        return 0
    if args.action == "add":
        add(p, args.name, args.destination, args.port)
        print(f"added {args.name}. Each `dte remote exec {args.name}` sends ALL committed files of the chosen commit "
              f"to {args.destination}: whoever administers that machine can read them.")
        return 0
    if args.action == "remove":
        remove(p, args.name)
        print(f"removed {args.name}")
        return 0
    if args.action == "check":
        state, facts, detail = check(p, args.name)
        print(f"{args.name}: {state}" + (f" ({detail})" if detail else ""))
        if state in HELP:
            print(f"  {HELP[state]}")
        for tool, found in facts.get("tools", {}).items():
            print(f"  {clean(str(tool)):8} {clean(str(found or 'missing'))[:80]}")
        if facts:
            print(clean(f"  cpus {facts.get('cpus')}, memory {facts.get('memory_mib')} MiB"
                        f" ({facts.get('available_mib')} available)")[:200])
        return 0 if state == "READY" else 1
    record, ref = execute(p, args.name, args.command, args.sha, args.timeout)
    if record["output"]:
        print(record["output"].rstrip("\n"))
        if (record["output_bytes"] or 0) > KEEP:
            print(f"[only the last {KEEP} of {record['output_bytes']} bytes]")
    print(f"{record['state']} {record['sha'][:12]} on {args.name}: {record['why']}\nevidence: {ref}")
    if not record["cleaned"]:
        print("no confirmation that the temporary directory there (dte-remote-*), if created, is gone")
    return EXITS[record["state"]]
