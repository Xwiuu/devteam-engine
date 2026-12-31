"""Claude Code: the reference adapter (resume, usage, failure signals). Approvals stay native unless DTE_CLAUDE_ARGS says otherwise."""
import json, os, shlex, subprocess
from pathlib import Path
from . import failure, identity
from .providers import Adapter
from .store import read_regular


# Documented hook (https://code.claude.com/docs/en/hooks#stopfailure): the CLI itself says why a turn ended in an API error.
# The transcript says it too, but its format is internal and "can break on any release". --safe-mode turns hooks off, so
# reviews and consultations still rely on the transcript.
REPORT = "dte-failure"
# Documented too (https://code.claude.com/docs/en/statusline): on every answer the CLI hands its status line the size of
# the context window, how full it is and, for a subscription, how much of each limit is used. Only `dte tui` reads it.
STATUS = "dte-status"
TRANSCRIPT = 128 << 20


def _hook(session, outbox=None, standing=""):
    """Settings that keep, under the session's own name, what the CLI says about a turn that failed and about its status.
    With an outbox, a turn that ends with nothing in it is told once how to hand in (https://code.claude.com/docs/en/hooks)."""
    keep = lambda where: (f'd="${{CLAUDE_CONFIG_DIR:-$HOME/.claude}}/{where}"; f="$d"/{shlex.quote(session)}; '
                          'mkdir -p "$d" && cat > "$f.tmp" && mv "$f.tmp" "$f.json"')
    command = keep(REPORT)
    hooks = {"StopFailure": [{"hooks": [{"type": "command", "timeout": 5, "command": command}]}]}
    if outbox and standing:
        say = json.dumps({"decision": "block", "reason": "Nothing has been handed in yet. If something you started is still running, wait for it; "
                          f"if work is left, go on. Then finish as agreed:\n{standing}"})
        there = " || ".join(f"[ -e {shlex.quote(str(Path(outbox) / name))} ]" for name in ("handoff.json", "blocked.json"))
        nudge = f"{there} || grep -q '\"stop_hook_active\": *true' || printf '%s' {shlex.quote(say)}"
        hooks["Stop"] = [{"hooks": [{"type": "command", "timeout": 5, "command": nudge}]}]
    return json.dumps({"statusLine": {"type": "command", "command": f"{keep(STATUS)}; echo DTE"}, "hooks": hooks})


class Claude(Adapter):
    name, binary = "claude", "claude"
    capabilities = frozenset({"worker", "interactive", "resume", "usage", "skills", "review", "standing"})

    state = None                        # set when sandboxed agents keep their CLI home under the project state

    def __init__(self, model="sonnet", state=None):
        self.model = model
        if state:
            self.state = Path(state)

    def executable(self):
        return os.environ.get("DTE_CLAUDE_BIN", "claude")

    def _base(self, session, resume):
        return [self.executable(), "--resume" if resume else "--session-id", session,
                *shlex.split(os.environ.get("DTE_CLAUDE_ARGS", ""))]

    def worker(self, session, prompt, resume, writable=(), model=None, standing=""):   # asks through its own permissions
        if resume:
            prompt = "You were interrupted. Check your worktree, then finish.\n" + prompt
        # a long conversation is summarised by the CLI and loses the first prompt's exact words; the system prompt stays
        keep = ["--append-system-prompt", standing] if standing else []
        return [*self._base(session, resume), "--settings", _hook(session, next(iter(writable), None), standing), "--model", model or self.model, *keep, prompt]

    def structured(self):
        """Can this CLI hold an answer to a JSON schema (https://code.claude.com/docs/en/headless)? Asked once."""
        if "_structured" not in self.__dict__:
            try:
                said = subprocess.run([self.executable(), "--help"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
            except (OSError, subprocess.TimeoutExpired):
                said = ""
            self._structured = "--json-schema" in said
        return self._structured

    def reviewer(self, session, prompt, resume=False, schema=None):
        """A review session without user CLAUDE.md, skills, plugins, hooks or MCP: workers can write there. Fresh, unless it is asked
        again: `resume` is then why, or True when it stopped without answering. With a schema it has no screen, and the CLI prints the answer."""
        if resume:
            why = "You ended your turn without writing the answer." if resume is True else resume
            prompt = f"{why} What you have read is above or in the summary: finish now.\n{prompt}"
        form = ["-p", "--output-format", "json", "--json-schema", json.dumps(schema)] if schema else []
        return [*self._base(session, resume), "--safe-mode", *form, "--model", self.model, prompt]

    def role(self, session, role, resume):
        # no prompt argument: an idle permanent pane costs no tokens
        return [*self._base(session, resume), "--append-system-prompt",
                f"{identity.render(role)}\n\nYou are a permanent DTE pane. Wait for instructions."]

    def _records(self, session, where="projects/*/{}.jsonl"):
        homes = [Path.home() / ".claude"]
        if self.state:
            homes += list(self.state.glob("agent-home/*/claude"))
        found = []
        for home in homes:                  # a worker writes its own: regular files that stay inside, nothing else
            for path in home.glob(where.format(session)):
                if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(home.resolve()):
                    found.append(path)
        return found

    def has_session(self, session):
        return bool(self._records(session))

    def _parsed(self, path):
        """(usage by message id, last assistant entry, skills invoked) of one transcript; parsed again only when
        the file changed: transcripts are large and the controller looks at them on every pass."""
        info = path.stat()
        key, cache = (info.st_mtime_ns, info.st_size), self.__dict__.setdefault("_cache", {})
        if cache.get(path, (None,))[0] != key:
            usage, last, skills = {}, None, []
            # the agent can write this file: one too large to be a conversation is not loaded
            for line in path.read_text(errors="ignore").splitlines() if info.st_size <= TRANSCRIPT else ():
                if last and '"type":"user"' in line and not last.get("dte_followed"):
                    last = {**last, "dte_followed": True}              # something came after it: a new turn has begun
                if '"assistant"' not in line and '"Skill"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                    message = entry.get("message") or {}
                    blocks = message.get("content") if isinstance(message.get("content"), list) else []
                    skills += [b["input"]["skill"] for b in blocks
                               if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Skill"]
                    if entry["type"] != "assistant":
                        continue
                    last = entry
                    if message.get("model") != "<synthetic>" and message.get("usage") and message.get("id"):
                        usage[message["id"]] = message["usage"]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
            cache[path] = (key, usage, last, skills)
        return cache[path][1:]

    def loaded_skills(self, session):
        """Skills this session actually invoked, from its transcript."""
        return list(dict.fromkeys(name for path in self._records(session) for name in self._parsed(path)[2]))

    def progress(self, session):
        return max((p.stat().st_size for p in self._records(session)), default=0)

    def failure(self, session, since):
        """Class of the API error that ended this execution's last turn, if it still stands."""
        if said := self.ended(session, since):
            text = f"{said.get('last_assistant_message', '')} {said.get('error_details', '')}"
            return failure.classify({"error": said.get("error"), "text": text})
        last = self._last(session)
        if not last or not last.get("isApiErrorMessage") or failure.epoch(last.get("timestamp")) < since:
            return None
        try:
            text = last["message"]["content"][0]["text"]
        except (KeyError, IndexError, TypeError):
            text = ""
        return failure.classify({"error": last.get("error"), "status": last.get("apiErrorStatus"), "text": text})

    def _last(self, session):
        return next((e for p in self._records(session) if (e := self._parsed(p)[1])), None)

    def finished_at(self, session):
        last = self._last(session)
        over = last and not last.get("isApiErrorMessage") and not last.get("dte_followed") and (last.get("message") or {}).get("stop_reason") == "end_turn"
        return failure.epoch(last.get("timestamp")) if over else None

    def failed_at(self, session):
        """When the error that stands as this session's last answer was written, or None."""
        last = self._last(session)
        return failure.epoch(last.get("timestamp")) if last and last.get("isApiErrorMessage") else None

    def ended(self, session, since):
        said, last = self.reported(session), self._last(session)
        if not said or said["at"] < since:
            return None
        went_on = last and not last.get("isApiErrorMessage") and failure.epoch(last.get("timestamp")) > said["at"]
        return None if went_on else said

    def reported(self, session):
        """What the StopFailure hook wrote for this session, with the time it did, or None."""
        for path in self._records(session, REPORT + "/{}.json"):
            try:
                said = json.loads(read_regular(path) or b"")
                if isinstance(said, dict):
                    return {**said, "at": path.stat().st_mtime}
            except (OSError, ValueError):
                continue
        return None

    def usage(self, session):
        """Tokens the API reported, one entry per message; None when this session left no figures."""
        seen = {}
        for path in self._records(session):
            seen.update(self._parsed(path)[0])
        if not seen:
            return None
        names = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
                 "cache_write_tokens": "cache_creation_input_tokens", "cache_read_tokens": "cache_read_input_tokens"}
        return {k: sum(u.get(v) or 0 for u in seen.values()) for k, v in names.items()}
