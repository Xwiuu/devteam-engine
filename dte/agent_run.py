#!/usr/bin/env python3
"""Runs the headless form of an agent CLI inside its pane and sandbox: shows what it does in plain lines, and keeps what it reported
about itself in one record of a single shape, for the controller and for `dte tui`.
usage: agent_run.py PROVIDER SESSION PROMPT -- COMMAND...        PROMPT goes to its stdin; the record is $DTE_SESSION_DIR/SESSION.json

Only documented output is read: `codex exec --json` (learn.chatgpt.com/docs/non-interactive-mode), `agy -p --output-format stream-json`
(antigravity.google/docs/cli/headless), `opencode|kilo run --format json`. Codex says limits and context only in its rollout file,
which is not a stable interface: what is missing there stays unknown. The agent can write this record, so nobody takes it for proof."""
import glob, json, os, signal, subprocess, sys, threading, time

TEXT, SILENCE = 4000, int(os.environ.get("DTE_SILENCE", 2400))


def plain(text):
    return "".join(c if c.isprintable() or c == "\n" else " " for c in str(text))


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else 0


class Record:
    def __init__(self, provider, session, directory):
        self.path = os.path.join(directory, f"{session}.json")
        os.makedirs(directory, exist_ok=True)
        try:
            with open(self.path) as f:
                before = json.load(f)
        except (OSError, ValueError):
            before = {}
        keep = {k: before.get(k) for k in ("native", "model", "window") if before.get(k)}
        self.d = {"provider": provider, "session": session, "tokens": before.get("tokens") or {}, "responses": before.get("responses") or 0,
                  "tools": before.get("tools") or {}, "limits": before.get("limits") or [], "cost_usd": before.get("cost_usd"), **keep,
                  "state": "RUNNING", "started": time.time(), "error": None}
        self.saved = 0.0
        self.save(True)

    def save(self, now=False):
        if not now and time.time() - self.saved < 0.5:
            return
        self.saved = self.d["at"] = time.time()
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.d, f)
        os.replace(self.path + ".tmp", self.path)

    def add(self, **tokens):
        for k, v in tokens.items():
            if v is None:
                continue                        # not said: it stays unknown, which is not zero
            self.d["tokens"][k] = self.d["tokens"].get(k, 0) + number(v)

    def tool(self, name):
        name = plain(name)[:60]
        self.d["tools"][name] = self.d["tools"].get(name, 0) + 1
        self.d["last_tool"] = name

    def failed(self, text, code="", status=None):
        self.d["error"] = {"text": plain(text)[:TEXT], "code": str(code or "")[:80], "status": status if isinstance(status, int) else None}


def say(text, mark=" "):
    for line in plain(text).strip().split("\n")[:40]:
        print(f"{mark} {line[:400]}", flush=True)


def codex(r, e):
    kind, item = e.get("type"), e.get("item") or {}
    if kind == "thread.started":
        r.d["native"] = e.get("thread_id")
    elif kind == "item.started" and item.get("type") == "command_execution":
        r.tool("command")
        say(item.get("command", ""), "$")
    elif kind == "item.completed" and item.get("type") == "agent_message":
        r.d["responses"] += 1
        say(item.get("text", ""))
    elif kind == "item.completed" and item.get("type") == "file_change":
        r.tool("edit")
        say(", ".join(str(c.get("path")) for c in item.get("changes") or [] if isinstance(c, dict)), "~")
    elif kind == "turn.completed":
        r.d["error"], u = None, e.get("usage") or {}
        if not r.d.get("rollout"):
            r.add(input=None if u.get("input_tokens") is None else max(0, number(u["input_tokens"]) - number(u.get("cached_input_tokens"))), cache_read=u.get("cached_input_tokens"), output=u.get("output_tokens"))
        return "FINISHED"
    elif kind == "turn.failed":
        r.failed((e.get("error") or {}).get("message", "the turn failed"))
        return "FAILED"
    elif kind == "error":                       # also said while it is still trying again: only the end of the run makes it a failure
        r.failed(e.get("message", ""))
        say(e.get("message", ""), "!")


class Rollout:
    """What Codex writes about tokens, context and limits beside the conversation. Read from where the last look ended."""
    def __init__(self):
        self.path, self.at = None, 0

    def look(self, r):
        native = r.d.get("native")
        if not native or not str(native).replace("-", "").isalnum():
            return
        if not self.path:
            self.path = next(iter(glob.glob(os.path.join(os.environ.get("CODEX_HOME", ""), "sessions/*/*/*", f"rollout-*{native}.jsonl"))), None)
        if not self.path:
            return
        with open(self.path, "rb") as f:
            f.seek(self.at)
            raw = f.read(8 << 20)
        whole = raw[:raw.rfind(b"\n") + 1]
        self.at += len(whole)
        for line in whole.splitlines():
            if b"token_count" not in line and b"codex_error_info" not in line and b"turn_context" not in line:
                continue
            try:
                e = json.loads(line)
                self.take(r, e.get("type"), e.get("payload") or {})
            except (ValueError, AttributeError, TypeError):
                continue

    def take(self, r, kind, p):
        if kind == "turn_context" and p.get("model"):
            r.d["model"] = plain(p["model"])[:80]
        if p.get("type") == "error" and p.get("codex_error_info"):
            info = p["codex_error_info"]
            r.failed(p.get("message", ""), info if isinstance(info, str) else next(iter(info), ""))
        if p.get("type") != "token_count":
            return
        info = p.get("info") or {}
        if total := info.get("total_token_usage"):
            r.d["rollout"] = True                                       # of the whole session, resumed or not: it replaces, never adds
            r.d["tokens"] = {"input": max(0, number(total.get("input_tokens")) - number(total.get("cached_input_tokens"))),
                             "cache_read": number(total.get("cached_input_tokens")), "cache_write": number(total.get("cache_write_input_tokens")),
                             "output": number(total.get("output_tokens"))}
            r.d["context"] = number((info.get("last_token_usage") or {}).get("total_tokens")) or None
            r.d["window"] = number(info.get("model_context_window")) or None
        limits = p.get("rate_limits") or {}
        found = [{"name": {300: "five hour", 10080: "seven day"}.get(w.get("window_minutes"), f"{w.get('window_minutes')} min"),
                  "used_percent": w["used_percent"], "resets_at": w.get("resets_at")}
                 for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float))]
        r.d["limits"] = found or r.d["limits"]


def agy(r, e):
    kind = e.get("event")
    body = e.get(kind) if isinstance(e.get(kind), dict) else {}
    r.d["native"] = e.get("conversation_id") or body.get("conversation_id") or r.d.get("native")
    if kind == "init" and body.get("model"):
        r.d["model"] = plain(body["model"])[:80]
    if kind == "step_update" and body.get("state") == "DONE":
        if u := body.get("usage"):
            cached = number(u.get("cache_read_tokens"))
            r.add(input=max(0, number(u.get("input_tokens")) - cached), cache_read=cached, output=u.get("output_tokens"))
            if body.get("step_type") == "agent_response":
                r.d["responses"] += 1
                r.d["context"] = number(u.get("total_tokens")) or None
        if body.get("step_type") == "tool":
            r.tool(body.get("tool_name", "tool"))
            given = (body.get("tool_info") or {}).get("parameters") or {}
            say(given.get("CommandLine") or body.get("tool_name", ""), "$")
    if kind == "step_update" and body.get("text_delta"):
        print(plain(body["text_delta"]), end="", flush=True)
    if kind == "result":
        if body.get("status") == "SUCCESS":
            r.d["error"] = None
            return "FINISHED"
        r.failed(body.get("error") or body.get("status") or "the run failed", body.get("status"))
        return "FAILED"


def opencode(r, e):
    kind, part = e.get("type"), e.get("part") or {}
    r.d["native"] = e.get("sessionID") or r.d.get("native")
    if kind == "text":
        say(part.get("text", ""))
    elif kind == "tool_use":
        r.tool(part.get("tool", "tool"))
        given = (part.get("state") or {}).get("input") or {}
        say(given.get("command") or given.get("filePath") or part.get("tool", ""), "$")
    elif kind == "step_finish":
        t = part.get("tokens") or {}
        cache = t.get("cache") or {}
        r.add(input=t.get("input"), output=None if t.get("output") is None else number(t["output"]) + number(t.get("reasoning")), cache_read=cache.get("read"), cache_write=cache.get("write"))
        r.d["context"] = number(t.get("input")) + number(cache.get("read")) + number(cache.get("write")) + number(t.get("output")) or None
        if isinstance(part.get("cost"), (int, float)):
            r.d["cost_usd"] = round(number(r.d.get("cost_usd")) + part["cost"], 6)
        r.d["responses"] += 1
        r.d["error"] = None                                             # an error it went on from
    elif kind == "error":
        said = e.get("error")
        data = said.get("data") if isinstance(said, dict) and isinstance(said.get("data"), dict) else {}
        r.failed(data.get("message") or (said if isinstance(said, str) else json.dumps(said)), said.get("name") if isinstance(said, dict) else "", data.get("statusCode"))
        say(r.d["error"]["text"], "!")


READERS = {"codex": codex, "agy": agy, "opencode": opencode, "kilo": opencode}


def main():
    provider, session, prompt = sys.argv[1:4]
    command = sys.argv[5:]
    r = Record(provider, session, os.environ["DTE_SESSION_DIR"])
    if os.environ.get("DTE_MODEL"):
        r.d["asked_model"] = os.environ["DTE_MODEL"]
    print(f"DTE: {provider}, session {session}. It works without a prompt of its own: what it does is shown here.", flush=True)
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda s, _: child.send_signal(s))
    complaints, heard, hung = [], [time.time()], []

    def tell():
        try:
            child.stdin.write(prompt)
            child.stdin.close()
        except OSError:
            pass
    threading.Thread(target=tell, daemon=True).start()

    def watch():                                # OpenCode and Kilo say nothing while they wait for a limit to end, which can take days
        while child.poll() is None:
            time.sleep(5)
            if time.time() - heard[0] > SILENCE:
                hung.append(True)
                child.terminate()
                return
    if provider in ("opencode", "kilo"):
        threading.Thread(target=watch, daemon=True).start()

    def listen():
        for line in child.stderr:
            complaints.append(line[:500])
            del complaints[:-40]
    ear = threading.Thread(target=listen, daemon=True)
    ear.start()
    rollout, ended = Rollout() if provider == "codex" else None, None

    def read_rollout():
        try:
            if rollout:
                rollout.look(r)
        except OSError:
            pass
    for line in child.stdout:
        heard[0] = time.time()
        try:
            e = json.loads(line)
        except ValueError:
            complaints.append(line[:500])
            continue
        if isinstance(e, dict):
            try:
                ended = READERS[provider](r, e) or ended
            except (AttributeError, TypeError, KeyError, ValueError):
                complaints.append(f"an event of another form: {line[:200]}")
            if time.time() - r.saved > 0.5:
                read_rollout()
            r.save()
    code = child.wait()
    ear.join(2)
    said = r.d["error"]
    read_rollout()
    if hung:
        r.failed(f"nothing was heard from it for {SILENCE // 60} minutes: it may be waiting for a limit to end", "dte_silence")
    if not hung and ended != "FAILED" and code == 0 and not (said and ended is None):
        r.d.update(state="FINISHED", error=None)
    else:
        if not r.d["error"]:
            r.failed("".join(complaints)[-TEXT:] or f"it ended with {code} and said nothing")
        r.d["state"] = "FAILED"
        say(r.d["error"]["text"], "!")
    r.d["exit"] = code
    r.save(True)
    print(f"\nDTE: {provider} ended its turn ({r.d['state'].lower()}).", flush=True)
    sys.exit(code if code >= 0 else 128 - code)


if __name__ == "__main__":
    main()
