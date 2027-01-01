#!/usr/bin/env python3
"""First process inside the strict sandbox: keep only the environment an agent or a check needs, then exec. `--outside` does the same
just before bubblewrap starts, whose own environment can be read from the inside in /proc."""
import os, socket, sys, threading

KEEP = ("PATH", "HOME", "TERM", "COLORTERM", "LANG", "TZ", "SHELL", "USER", "LOGNAME", "PYTHONDONTWRITEBYTECODE",
        "CLAUDE_CONFIG_DIR", "CODEX_HOME", "CLAUDE_CODE_AUTO_COMPACT_WINDOW", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
        "CLAUDE_CODE_PROMPT_CACHE_TTL", "CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL")
# set by sandbox.py for the one provider it starts, and listed there: never taken from the owner's environment
GIVEN = tuple(filter(None, os.environ.get("DTE_GIVEN", "").split(",")))
PREFIXES = ("LC_", "DTE_", "GIT_")



def pipe(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def relay(path):
    """A loopback port inside the sandbox's own network, piped to the controller's broker. Returns the port."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    if os.fork():
        port = listener.getsockname()[1]
        listener.close()
        return port
    os.setsid()                                     # away from the terminal; the namespace ends it with the agent
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)

    def serve(client):
        with client, socket.socket(socket.AF_UNIX) as broker:
            directory = os.open(os.path.dirname(path), os.O_PATH | os.O_DIRECTORY)
            try:
                broker.connect(f"/proc/self/fd/{directory}/{os.path.basename(path)}")
            finally:
                os.close(directory)
            up = threading.Thread(target=pipe, args=(client, broker), daemon=True)
            up.start()
            pipe(broker, client)
    while True:
        threading.Thread(target=serve, args=(listener.accept()[0],), daemon=True).start()


env = {k: v for k, v in os.environ.items() if k in KEEP or k in GIVEN or k.startswith(PREFIXES)}
if sys.argv[1] == "--outside":
    os.execvpe(sys.argv[2], sys.argv[2:], env)
api = os.environ.get("DTE_API_SOCKET")
for who in ("AUTHOR", "COMMITTER"):
    env.setdefault(f"GIT_{who}_NAME", "dte-worker")
    env.setdefault(f"GIT_{who}_EMAIL", "dte-worker@localhost")
if api:
    env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{relay(api)}"
    env["CLAUDE_CODE_OAUTH_TOKEN"] = "dte-brokered"             # a placeholder: the real one stays outside
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
if egress := os.environ.get("DTE_EGRESS_SOCKET"):                # tunnels to this provider's addresses, and to nothing else
    way = f"http://127.0.0.1:{relay(egress)}"
    env.update({name: way for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
os.execvpe(sys.argv[1], sys.argv[1:], env)
