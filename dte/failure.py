"""Why an execution stopped working. Structured fields decide; text only separates two cases inside one field.
Signals are the ones Claude Code writes in its transcript (same values as its StopFailure hook)."""
import re
from datetime import datetime

CLASSES = ("QUOTA_EXHAUSTED", "RATE_LIMITED", "AUTH_REQUIRED", "PROVIDER_UNAVAILABLE", "PROCESS_CRASHED",
           "NETWORK_ERROR", "TASK_BLOCKED", "INPUT_UNVERIFIED", "UNKNOWN", "PROJECT_LIMIT", "CONTEXT_EXHAUSTED")
(QUOTA_EXHAUSTED, RATE_LIMITED, AUTH_REQUIRED, PROVIDER_UNAVAILABLE, PROCESS_CRASHED, NETWORK_ERROR, TASK_BLOCKED,
 INPUT_UNVERIFIED, UNKNOWN, PROJECT_LIMIT, CONTEXT_EXHAUSTED) = CLASSES

BY_ERROR = {"billing_error": QUOTA_EXHAUSTED, "authentication_failed": AUTH_REQUIRED,
            "oauth_org_not_allowed": AUTH_REQUIRED, "account_on_hold": AUTH_REQUIRED,
            "cloud_credential_error": AUTH_REQUIRED, "model_not_found": PROVIDER_UNAVAILABLE}
USAGE_LIMIT = re.compile(r"hit your .{0,20}limit|out of usage credits|spend limit reached", re.I)
OWN_LIMIT = "dte: the call or token limit of this project has been reached"        # said by broker.py, as a 403
PLAN_LIMIT = "dte: the limit of the Claude plan is reached"                         # said by broker.py too, before extra usage could begin
CONNECTION = re.compile(r"connection|network|timed? ?out|ECONN|fetch failed", re.I)


LONG = re.compile(r"prompt is too long|context (window|length|limit)|maximum context|too many tokens in", re.I)


def classify(signal):
    """signal: {"error", "status", "text"} or None (nothing was reported)."""
    if signal is None:
        return None
    error, text = signal.get("error"), str(signal.get("text", ""))
    if signal.get("status") in (403, None) and OWN_LIMIT in text:       # the hook gives no status
        return PROJECT_LIMIT                    # the account is fine: signing in again would not help
    if signal.get("status") in (403, None) and PLAN_LIMIT in text:
        return QUOTA_EXHAUSTED
    if error == "invalid_request" and LONG.search(text):
        return CONTEXT_EXHAUSTED                # a smaller or newer conversation would do
    if error == "rate_limit":
        return QUOTA_EXHAUSTED if USAGE_LIMIT.search(text) else RATE_LIMITED
    if error == "server_error":
        return NETWORK_ERROR if CONNECTION.search(text) else PROVIDER_UNAVAILABLE
    return BY_ERROR.get(error, UNKNOWN)


# Names the other CLIs give their errors, in codes of their own. Codex: codex_error_info; OpenCode and Kilo: error.name.
CODES = {"usage_limit_exceeded": QUOTA_EXHAUSTED, "session_budget_exceeded": QUOTA_EXHAUSTED, "rate_limit_exceeded": RATE_LIMITED,
         "server_overloaded": PROVIDER_UNAVAILABLE, "unauthorized": AUTH_REQUIRED, "ProviderAuthError": AUTH_REQUIRED,
         "context_window_exceeded": CONTEXT_EXHAUSTED, "ContextOverflowError": CONTEXT_EXHAUSTED, "dte_silence": PROVIDER_UNAVAILABLE, "http_connection_failed": NETWORK_ERROR,
         "response_stream_connection_failed": NETWORK_ERROR, "response_stream_disconnected": NETWORK_ERROR}
BY_STATUS = {401: AUTH_REQUIRED, 402: QUOTA_EXHAUSTED, 403: AUTH_REQUIRED, 429: RATE_LIMITED, **dict.fromkeys((500, 502, 503, 504, 529), PROVIDER_UNAVAILABLE)}
# a bare number in a log is a line, a port or a size; a status is announced as one
_status = lambda codes: rf"(?:https?(?:/[\d.]+)?|status|code|error)\W{{0,3}}(?:(?:status|code)\W{{0,3}})*(?:{codes})\b(?!:\d)"
NO_MODEL = re.compile(r"model .{0,60}(not found|not supported|does not exist|not available)|unknown model", re.I)
# These CLIs report only when they gave up, often in words alone. In this order: an exhausted quota is also said with a 429
WORDS = ((QUOTA_EXHAUSTED, re.compile(r"usage limit|quota_exhausted|quota (was |has been |is )?(exceeded|exhausted|reached)|exhausted your (\w+ )?(quota|capacity)|insufficient (credit|balance|funds)|out of credits", re.I)),
         (CONTEXT_EXHAUSTED, LONG),
         (AUTH_REQUIRED, re.compile(_status("401") + r"|unauthori[sz]ed|authentication (required|expired|failed)|not logged in|please (log|sign) ?(back )?in|(log|sign) ?in again|refresh token|invalid api key|token (has )?expired", re.I)),
         (RATE_LIMITED, re.compile(_status("429") + r"|\(429\)|rate.?limit|too many requests|resource_exhausted", re.I)),
         (PROVIDER_UNAVAILABLE, re.compile(r"overloaded|at capacity|capacity_exhausted|unavailable|" + _status("50[0234]") + "|" + NO_MODEL.pattern, re.I)),
         (NETWORK_ERROR, CONNECTION))


def classify_text(code, status, text):
    """What another CLI said when it gave up: its own code first, then words that separate what one status mixes."""
    if code in CODES:
        return CODES[code]
    found = next((kind for kind, words in WORDS if words.search(str(text or ""))), None)
    by_status = BY_STATUS.get(status) if isinstance(status, int) else None
    if by_status and found not in (QUOTA_EXHAUSTED, CONTEXT_EXHAUSTED):
        return by_status
    return found or UNKNOWN


def epoch(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0
