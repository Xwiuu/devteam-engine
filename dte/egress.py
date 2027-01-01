"""The way out for an agent whose CLI talks to its own provider: a Unix socket that opens tunnels to that provider's addresses and to
nothing else. TLS passes through unopened: DTE neither sees nor touches what the CLI sends (docs/adr/0006-provedores.md)."""
import contextlib, os, re, socket, socketserver, threading, time
from pathlib import Path

from .broker import Bounded, address

ASKED = re.compile(rb"CONNECT ([A-Za-z0-9.-]{1,253}):(\d{1,5}) HTTP/1\.[01]\r\n")
HEAD, IDLE = 16384, 900


def allowed(host, hosts):
    """Exact names; `*.name` allows what is under it. Never an address in numbers."""
    host = host.lower().rstrip(".")
    return any(host == h or (h.startswith("*.") and host.endswith(h[1:])) for h in hosts)


def _pipe(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Handler(socketserver.BaseRequestHandler):
    def refuse(self, status, why):
        self.request.sendall(f"HTTP/1.1 {status}\r\ncontent-type: text/plain\r\nconnection: close\r\n\r\ndte: {why}\n".encode())

    def handle(self):
        self.request.settimeout(30)
        head = b""
        try:
            while b"\r\n\r\n" not in head:
                if len(head) > HEAD or not (data := self.request.recv(4096)):
                    return
                head += data
            asked = ASKED.match(head)
            if not asked:
                return self.refuse("405 Method Not Allowed", "only tunnels to the provider are opened")
            host, port = asked[1].decode(), int(asked[2])
            if port != 443 or not allowed(host, self.server.hosts):
                self.server.refused(host)
                return self.refuse("403 Forbidden", f"{host}:{port} is not an address of {self.server.provider}")
            try:
                out = self.server.connect(host, port)
            except OSError:
                return self.refuse("502 Bad Gateway", f"{host} cannot be reached")
            with out, self.server.tunnel(self.request, out):
                self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                if rest := head.split(b"\r\n\r\n", 1)[1]:
                    out.sendall(rest)
                for s in (self.request, out):
                    s.settimeout(IDLE)
                up = threading.Thread(target=_pipe, args=(self.request, out), daemon=True)
                up.start()
                _pipe(out, self.request)
                up.join(5)
        except OSError:
            pass


class Egress(Bounded):
    def __init__(self, path, provider, hosts, connect=lambda host, port: socket.create_connection((host, port), timeout=20), event=lambda host: None):
        self.provider, self.hosts, self.connect, self.event = provider, tuple(hosts), connect, event
        self.path, self.seen, self.lock, self.live = path, {}, threading.Lock(), set()
        Path(path).unlink(missing_ok=True)
        old = os.umask(0o177)
        directory = os.open(Path(path).parent, os.O_PATH | os.O_DIRECTORY)
        try:
            super().__init__(address(path, directory), Handler)
        finally:
            os.close(directory)
            os.umask(old)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def refused(self, host):
        """Said once an hour for each name, and for few names: an agent must not be able to fill the log."""
        with self.lock:
            self.seen = {h: at for h, at in self.seen.items() if time.time() - at < 3600}
            if host in self.seen or len(self.seen) > 50:
                return
            self.seen[host] = time.time()
        self.event(host)

    def handle_error(self, request, client_address):
        pass

    @contextlib.contextmanager
    def tunnel(self, *ends):
        with self.lock:
            self.live.update(ends)
        try:
            yield
        finally:
            with self.lock:
                self.live.difference_update(ends)

    def close(self):
        """Nothing new, and what is open ends now: a provider that is disabled is out at once."""
        self.shutdown()
        self.server_close()
        with self.lock:
            for s in self.live:
                with contextlib.suppress(OSError):
                    s.shutdown(socket.SHUT_RDWR)
        Path(self.path).unlink(missing_ok=True)


HOST = re.compile(r"(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,}")


class Ways:
    """One way out per provider the owner authorized, opened and closed as that changes."""
    def __init__(self, state, load, specs, event=lambda provider, host: None):
        self.state, self.load, self.specs, self.event, self.open = Path(state), load, specs, event, {}
        for left in self.state.glob("net-*/egress.sock"):           # of a controller that died: it leads nowhere
            left.unlink()

    def sync(self):
        wanted = {n: (*self.specs[n].hosts, *(c.get("hosts") or ())) for n, c in self.load().items() if c["authorized"] and n != "claude"}
        for name in [n for n, e in self.open.items() if e.hosts != wanted.get(n)]:
            self.open.pop(name).close()
        for name, hosts in wanted.items():
            if hosts and name not in self.open:
                directory = self.state / f"net-{name}"
                directory.mkdir(exist_ok=True)
                self.open[name] = Egress(directory / "egress.sock", name, hosts, event=lambda host, n=name: self.event(n, host))

    def close(self):
        while self.open:
            self.open.popitem()[1].close()
