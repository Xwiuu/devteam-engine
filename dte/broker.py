"""The only way out of an agent's sandbox: a Unix socket, served by the controller, that forwards model inference to
the Anthropic API and adds the credential there. The agent never holds it and cannot choose the destination."""
import contextlib, hashlib, http.client, json, os, re, socketserver, stat, threading, time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from . import prices
from .store import atomic, read_regular

HOST = "api.anthropic.com"
ROUTES = {("POST", "/v1/messages"), ("POST", "/v1/messages/count_tokens"), ("HEAD", "/api/hello")}
# request headers that go upstream; anything else, the caller's own credentials and cookies included, is dropped
FORWARD = ("content-type", "accept", "user-agent", "x-app")
RETURN = ("content-type", "retry-after", "x-should-retry", "request-id")
LIMIT = 32 * 1024 * 1024
PLAN_TOKEN = "sk-ant-oat"                # what `claude setup-token` makes: it uses a Claude plan, never an API account
PLAN_FULL = 98.0                        # percent of a window after which no request begins: beyond 100 an account may pay extra
PLAN_LIMIT = "dte: the limit of the Claude plan is reached, and extra usage is never used"
LIMITS = "anthropic-ratelimit-"         # response headers that say how much of the account's limits is used


def reaches_elsewhere(body):
    """Server-side features that would make the API open addresses or run tools on the caller's behalf."""
    if body.get("mcp_servers") or body.get("container"):
        return True
    if any(t.get("type", "custom") != "custom" for t in body.get("tools") or []):
        return True

    def by_url(value):                  # documents and images fetched by address; a tool's own arguments are data
        if isinstance(value, dict):
            source = value.get("source")
            return (isinstance(source, dict) and source.get("type") == "url") or any(
                by_url(v) for k, v in value.items() if k != "input")
        return isinstance(value, list) and any(by_url(v) for v in value)
    return by_url(body.get("messages")) or by_url(body.get("system"))


def windows(headers, told=None):
    """How full each window of the plan is, from the last answer's headers, which came at `told`: [{"name", "used_percent", "resets_at"}].
    One that is full and does not say until when is asked again after the length of the shortest."""
    h, u, out = {str(k).lower(): str(v) for k, v in headers.items()}, f"{LIMITS}unified-", []
    def number(key):
        try:
            return v if 0 <= (v := float(h[key])) < 1e12 else None
        except (KeyError, ValueError):
            return None
    for key in h:
        if key.startswith(u) and key.endswith("-utilization") and "overage" not in key and (used := number(key)) is not None:
            name = key[len(u):-len("-utilization")]
            out.append({"name": {"7d": "weekly"}.get(name, name)[:30], "used_percent": round(used * 100, 1), "resets_at": number(f"{u}{name}-reset")})
    extra = h.get(f"{u}overage-in-use", "").lower() not in ("", "false", "0") or h.get(f"{u}representative-claim") == "overage"
    if extra or (h.get(f"{u}status") == "rejected" and not any(w["used_percent"] >= PLAN_FULL for w in out)):
        out.append({"name": "plan", "used_percent": 100.0, "resets_at": number(f"{u}reset") or max((w["resets_at"] or 0 for w in out if w["used_percent"] >= PLAN_FULL), default=0) or None})
    return [{**w, "resets_at": w["resets_at"] or (told + 5 * 3600 if told and w["used_percent"] >= PLAN_FULL else None)} for w in out]


def unambiguous(pairs):
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("repeated key")     # the API might read the one this filter did not
    return dict(pairs)


class Handler(BaseHTTPRequestHandler):
    def address_string(self):
        return "sandbox"

    def log_message(self, *args):       # request lines could carry anything the agent chose to put there
        pass

    def refuse(self, status, why, kind="permission_error", headers=()):
        body = json.dumps({"type": "error", "error": {"type": kind, "message": f"dte: {why}"}}).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def forward(self):
        length = self.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > LIMIT or self.headers.get("transfer-encoding"):
            return self.refuse(403, "unacceptable request body")
        body = self.rfile.read(int(length))     # read before any refusal, or the caller sees a broken pipe
        if (self.command, self.path.split("?")[0]) not in ROUTES:
            return self.refuse(403, "only model inference is allowed")
        asked = {}
        if self.command == "POST":
            try:
                asked = json.loads(body, object_pairs_hook=unambiguous)
                if self.server.limits.get("model") and self.server.limits["model"] not in str(asked.get("model")):
                    return self.refuse(403, "this model is not allowed by the project's policy")
                if self.server.limits.get("plan") and (no := beyond_the_plan(asked, self.headers.get("anthropic-beta", ""))):
                    return self.refuse(403, no)
                if reaches_elsewhere(asked):
                    return self.refuse(403, "server-side tools, MCP servers and URL sources are not allowed")
            except (ValueError, RecursionError, AttributeError, TypeError):
                return self.refuse(403, "the body is not an unambiguous JSON request")
        token, why = read_credential(self.server.token)
        if not token:
            return self.refuse(401, why)
        if self.server.limits.get("plan") and not token.startswith(PLAN_TOKEN):
            return self.refuse(401, "the stored credential is not one of a Claude plan: run `dte login`")
        inference = (self.command, self.path.split("?")[0]) == ("POST", "/v1/messages")
        if inference and (no := self.server.admit()):
            if no == "plan":
                return self.refuse(403, PLAN_LIMIT.removeprefix("dte: "))
            if no == "limit":
                return self.refuse(403, "the call or token limit of this project has been reached")
            return self.refuse(429, "waiting for the answers under way, which may use up this project's limit",
                               "rate_limit_error", (("retry-after", "5"), ("x-should-retry", "true")))
        headers = {k: v for k, v in self.headers.items() if k.lower() in FORWARD or k.lower().startswith("anthropic-")}
        headers["Authorization"] = f"Bearer {token}"
        upstream = None
        try:
            upstream = self.server.connect()
            upstream.request(self.command, self.path, body or None, headers)
            reply = upstream.getresponse()
            self.send_response(reply.status)
            for k, v in reply.getheaders():
                if k.lower() in RETURN or k.lower().startswith(LIMITS):
                    self.send_header(k, v)
            self.server.reported(reply.getheaders())
            self.end_headers()                              # HTTP/1.0: the body ends when the connection does
            used, tail = {}, b""
            while self.command != "HEAD" and (chunk := reply.read1(65536)):
                tail += chunk
                for key, value in USAGE.findall(tail):      # counts are cumulative inside one response
                    used[key.decode()] = max(used.get(key.decode(), 0), int(value))
                tail = tail[-200:]
                self.wfile.write(chunk)                     # as it arrives: responses are streams
                self.wfile.flush()
        except (OSError, http.client.HTTPException, ValueError):
            self.close_connection = True
        finally:
            if upstream:
                upstream.close()
            if inference:
                self.server.spend(locals().get("used", {}), asked)

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_CONNECT = lambda self: self.forward()


COUNTED = {"input_tokens": "input", "output_tokens": "output", "cache_creation_input_tokens": "cache_write",
           "cache_read_input_tokens": "cache_read"}
USAGE = re.compile(rb'"(input_tokens|output_tokens|cache_creation_input_tokens|cache_read_input_tokens|ephemeral_5m_input_tokens)"\s*:\s*(\d+)')


def credential():
    """Where the token made for DTE is: readable by its owner alone, ignored by Git, hidden from every sandbox. It outlives a restart, so that
    nobody has to make another one-year token each time; one that an earlier version kept in memory still serves."""
    if path := os.environ.get("DTE_CLAUDE_TOKEN_FILE"):
        return Path(path)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and (earlier := Path(runtime) / "dte/claude.token").exists():
        return earlier
    return stored()


def stored():
    from .project import base
    return base() / "logins/claude/token"


def beyond_the_plan(asked, beta):
    """Requests that an account with extra usage turned on pays apart even below the plan's limits
    (https://code.claude.com/docs/en/costs, https://support.claude.com/en/articles/12429409)."""
    model = str(asked.get("model"))
    if asked.get("speed") == "fast":
        return "fast mode is billed as extra usage: DTE uses only the plan"
    if "fable" in model or ("-4-6" in model and "context-1m" in beta):
        return f"{model[:60]} may be billed as extra usage: DTE uses only the plan"
    return ""


def kept_out(directory):
    """Does Git leave everything in this folder alone, whatever repository is around it?"""
    try:
        return (Path(directory) / ".gitignore").read_text() == "*\n"
    except OSError:
        return False


def read_credential(path):
    """(token, why it cannot be used)."""
    try:
        path = Path(path).resolve()
        if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            return "", "the credential file is open to other users (chmod 600)"
        if any((d / ".git").exists() for d in path.parents) and not kept_out(path.parent):
            return "", "the credential file is inside a Git repository"
        token = path.read_text().strip()
    except (OSError, TypeError, ValueError):
        token = ""
    return token, "" if token else "no credential has been provisioned"


def address(path, directory):
    """A Unix socket address has room for about 100 bytes: go through a descriptor of its directory."""
    return f"/proc/self/fd/{directory}/{Path(path).name}"


class Bounded(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """A thread per connection, up to a number: an agent must not use up the threads and descriptors of the controller."""
    daemon_threads, most = True, 64

    def __init__(self, *args):
        self.slots = threading.BoundedSemaphore(self.most)
        super().__init__(*args)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def which(path):
    """Which login the limits belong to: enough to tell two apart, and nothing of the token."""
    return hashlib.sha256(b"dte-limits:" + read_credential(path)[0].encode()).hexdigest()[:12]


class Broker(Bounded):

    def __init__(self, path, token, connect=lambda: http.client.HTTPSConnection(HOST, timeout=600), limits=None,
                 ledger=None):
        """`limits`: requests, tokens (all kinds, cache included), usd (list price) and model (substring); 0 or ""
        lifts one."""
        self.token, self.connect, self.limits = token, connect, limits or {}
        self.ledger, self.lock = Path(ledger) if ledger else None, threading.Lock()
        try:
            self.used = json.loads(self.ledger.read_text())
        except (AttributeError, FileNotFoundError):
            self.used = {"requests": 0, "tokens": 0}
        if "usd" not in self.used:
            self.used.update({"usd": 0.0, **dict.fromkeys(COUNTED.values(), 0), "unpriced": self.used["requests"]})
        self.flying, self.largest, self.headers, self.told, self.told_to = 0, {"tokens": 0, "usd": 0.0}, {}, None, None
        if self.ledger:
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):      # what an earlier controller was last told still holds
                kept = json.loads(read_regular(self.ledger.with_name("api-limits.json")))
                self.headers, self.told, self.told_to = dict(kept["headers"]), float(kept["at"]), kept.get("login")
        Path(path).unlink(missing_ok=True)
        old = os.umask(0o177)
        directory = os.open(Path(path).parent, os.O_PATH | os.O_DIRECTORY)
        try:
            super().__init__(address(path, directory), Handler)
        finally:
            os.close(directory)
            os.umask(old)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def login(self):
        return which(self.token)

    def _save(self):
        if self.ledger:
            atomic(self.ledger, self.used)

    def reported(self, headers):
        """Keep the last limits the API stated, word for word: for `dte tui`, and to stop before the plan is used up."""
        found = {k.lower()[:80]: v[:80] for k, v in headers if k.lower().startswith(LIMITS)}
        if found:
            self.headers, self.told, self.told_to = found, time.time(), self.login()
        if self.ledger and found:
            with self.lock, contextlib.suppress(OSError):           # a figure to show must not cost an answer
                atomic(self.ledger.with_name("api-limits.json"), {"at": round(time.time(), 1), "headers": found, "login": self.told_to})

    def admit(self):
        """"" and the call is counted; "plan" when the account's own limit is reached; "limit" when the project's limit is reached; "wait" when it could be, by the
        calls still being answered: a person is needed only for the first."""
        if self.limits.get("plan") and self.told_to and self.told_to != self.login():                   # of another account, or a plan signed in to again: it says nothing of this one
            self.headers, self.told_to = {}, None
        if self.limits.get("plan") and any(w["used_percent"] >= PLAN_FULL and not (w["resets_at"] and w["resets_at"] <= time.time()) for w in windows(self.headers, self.told)
                                           if w["name"] in ("5h", "weekly", "plan")):
            return "plan"
        with self.lock:
            if any(self.limits.get(k) and self.used[k] >= self.limits[k] for k in ("requests", "tokens", "usd")):
                return "limit"
            # what is still being answered will cost something too: as much as the largest request so far
            coming = {"requests": 0, **{k: self.flying * v for k, v in self.largest.items()}}
            if any(self.limits.get(k) and self.used[k] + coming[k] >= self.limits[k] for k in coming):
                return "wait"
            self.flying += 1
            self.used["requests"] += 1
            self._save()
            return ""

    def spend(self, used, asked):
        tokens = sum(used.get(k, 0) for k in COUNTED)
        usd = prices.cost(asked.get("model"), used, asked.get("speed") == "fast", asked.get("inference_geo") == "us")
        with self.lock:
            self.flying -= 1
            self.largest = {"tokens": max(self.largest["tokens"], tokens), "usd": max(self.largest["usd"], usd)}
            self.used["tokens"] += tokens
            self.used["usd"] = round(self.used["usd"] + usd, 6)
            for key, name in COUNTED.items():
                self.used[name] += used.get(key, 0)
            self._save()

    def handle_error(self, request, client_address):
        pass                                                # never a traceback with request contents

    def close(self):
        self.shutdown()
        self.server_close()
