"""What runs on the other machine. dte/remote.py sends this text over ssh at each call; nothing is installed or left
there. One request comes on stdin (a JSON line, then the tar of a commit) and one answer line goes out. The connection
stays open while the command runs: losing it, a signal or a timeout stops the command and removes the directory.
Runs on whatever Python the server has: keep it to 3.6 syntax."""
import base64, hashlib, json, os, platform, select, shutil, signal, subprocess, sys, tempfile, time

KEEP, PREPARE = 64 << 10, 600                       # bytes of output kept (the end); seconds to receive and unpack
SIGNALS = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT, signal.SIGALRM)
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin", "HOME": "/tmp", "LANG": "C.UTF-8"}
ETC = ("alternatives", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "passwd", "group", "nsswitch.conf", "localtime",
       "ssl", "pki", "crypto-policies")             # enough for system toolchains; the rest of /etc is not shown


class Gone(BaseException): pass


def gone(*_):
    for s in SIGNALS:                               # once: nothing may interrupt the cleaning
        signal.signal(s, signal.SIG_IGN)
    raise Gone()


def box(bwrap, tree):
    """An empty root with the system's /usr, the commit's files in /work, no network, no home, no capability."""
    args = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr"]
    for name in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
        if os.path.islink(name):
            args += ["--symlink", os.readlink(name), name]
        elif os.path.isdir(name):
            args += ["--ro-bind", name, name]
    for name in ETC:
        args += ["--ro-bind-try", "/etc/" + name, "/etc/" + name]
    return args + ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--bind", tree, "/work", "--chdir", "/work"]


def confined(tree, argv, stdin, seconds):
    """(exit code, or None if it did not run to its end; why; the end of the output; its size)."""
    end, tail, size, code = time.monotonic() + seconds, b"", 0, None
    status, inside = os.pipe()
    proc = subprocess.Popen([*box(shutil.which("bwrap"), tree), "--json-status-fd", str(inside), "--", *argv],
                            stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENV, pass_fds=(inside,))
    try:
        os.close(inside)
        while True:
            ready = select.select([proc.stdout, 0], [], [], max(0, end - time.monotonic()))[0]
            if 0 in ready and not os.read(0, 1):
                raise Gone()                        # the operator's side closed or the connection dropped
            if proc.stdout in ready:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                tail, size = (tail + chunk)[-KEEP:], size + len(chunk)
            if time.monotonic() >= end:
                return None, "timeout after %ds" % seconds, tail, size
        try:
            code = proc.wait(max(0.1, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            return None, "timeout after %ds" % seconds, tail, size
        os.set_blocking(status, False)
        try:
            ran = b'"exit-code"' in os.read(status, 65536)      # bwrap says so only if the command itself started
        except BlockingIOError:
            ran = False
        return (code, "", tail, size) if ran else (None, "bubblewrap could not run it", tail, size)
    finally:
        proc.kill()                                 # its pid namespace, and everything in it, ends with it
        proc.wait()
        os.close(status)


def version(tool):
    if not shutil.which(tool):
        return None
    try:
        out = subprocess.run([tool, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=10).stdout
        return out.decode(errors="replace").split("\n")[0][:80] or "?"
    except (OSError, subprocess.SubprocessError):
        return None


def probe(tree):
    tools = {name: version(name) for name in ("git", "bwrap", "tar")}
    memory = {}
    with open("/proc/meminfo") as f:
        for line in f:
            memory[line.split(":")[0]] = int(line.split()[1]) // 1024
    code, why, out = (1, "", b"") if not tools["bwrap"] else confined(tree, ["true"], subprocess.DEVNULL, 20)[:3]
    return {"tools": dict(tools, python3=platform.python_version()), "cpus": len(os.sched_getaffinity(0)),
            "memory_mib": memory.get("MemTotal"), "available_mib": memory.get("MemAvailable"), "confined": code == 0,
            "why": (why + " " + out.decode(errors="replace")[-300:]).strip()}


def execute(head, work, tree):
    missing = [t for t in ("bwrap", "tar") if not shutil.which(t)]
    if missing:
        return {"error": "missing on the remote: %s; nothing runs unconfined" % ", ".join(missing)}
    path, digest, left = os.path.join(work, "commit.tar"), hashlib.sha256(), head["size"]
    with open(path, "wb") as f:
        while left:
            chunk = sys.stdin.buffer.read(min(left, 1 << 20))
            if not chunk:
                raise Gone()
            f.write(chunk); digest.update(chunk); left -= len(chunk)
    if digest.hexdigest() != head["sha256"]:
        return {"error": "the files arrived damaged"}
    with open(path, "rb") as f:                     # unpacked inside the sandbox too: a link leads nowhere outside
        code, why, out, _ = confined(tree, ["tar", "-xof", "-"], f, PREPARE)
    if code != 0:
        return {"error": "cannot confine or unpack: %s %s" % (why, out.decode(errors="replace")[-300:])}
    os.unlink(path)
    signal.alarm(head["timeout"] + 60)
    began = time.monotonic()
    code, why, out, size = confined(tree, ["sh", "-c", "--", head["command"]], subprocess.DEVNULL, head["timeout"])
    return {"exit": code, "why": why, "output": base64.b64encode(out).decode(), "size": size,
            "seconds": round(time.monotonic() - began, 1)}


def remove(work):
    """Also what the command made unreadable. Its processes are gone, or going: try a few times."""
    for _ in range(20):
        for top, names, _files in os.walk(work):
            for path in [top] + [os.path.join(top, n) for n in names]:
                if not os.path.islink(path):
                    try:
                        os.chmod(path, 0o700)
                    except OSError:
                        pass
        shutil.rmtree(work, ignore_errors=True)
        if not os.path.lexists(work):
            return True
        time.sleep(0.1)
    return False


def main():
    for s in SIGNALS:
        signal.signal(s, gone)
    signal.alarm(PREPARE)
    head, work, answer = json.loads(sys.stdin.buffer.readline().decode()), None, {}
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)       # none between making the directory and knowing its name
    try:
        work = tempfile.mkdtemp(prefix="dte-remote-")
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
        tree = os.path.join(work, "tree")
        os.mkdir(tree)
        answer = probe(tree) if head["op"] == "probe" else execute(head, work, tree)
    except Gone:
        answer = {"error": "interrupted on the remote"}
    except Exception as e:
        answer = {"error": "%s: %s" % (type(e).__name__, e)}
    finally:
        for s in SIGNALS:
            signal.signal(s, signal.SIG_IGN)
        answer["cleaned"] = work is None or remove(work)
    try:
        sys.stdout.write("\n%s %s\n" % (head["nonce"], json.dumps(answer)))
        sys.stdout.flush()
    except OSError:
        pass                                        # nobody is listening any more


if __name__ == "__main__":
    main()
