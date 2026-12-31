"""Why an execution stopped working. Structured fields decide; text only separates two cases inside one field.
Signals are the ones Claude Code writes in its transcript (same values as its StopFailure hook)."""
import re
from datetime import datetime

CLASSES = ("QUOTA_EXHAUSTED", "RATE_LIMITED", "AUTH_REQUIRED", "PROVIDER_UNAVAILABLE", "PROCESS_CRASHED",
           "NETWORK_ERROR", "TASK_BLOCKED", "INPUT_UNVERIFIED", "UNKNOWN", "PROJECT_LIMIT")
(QUOTA_EXHAUSTED, RATE_LIMITED, AUTH_REQUIRED, PROVIDER_UNAVAILABLE, PROCESS_CRASHED, NETWORK_ERROR, TASK_BLOCKED,
 INPUT_UNVERIFIED, UNKNOWN, PROJECT_LIMIT) = CLASSES

BY_ERROR = {"billing_error": QUOTA_EXHAUSTED, "authentication_failed": AUTH_REQUIRED,
            "oauth_org_not_allowed": AUTH_REQUIRED, "account_on_hold": AUTH_REQUIRED,
            "cloud_credential_error": AUTH_REQUIRED, "model_not_found": PROVIDER_UNAVAILABLE}
USAGE_LIMIT = re.compile(r"hit your .{0,20}limit|out of usage credits|spend limit reached", re.I)
OWN_LIMIT = "dte: the call or token limit of this project has been reached"        # said by broker.py, as a 403
CONNECTION = re.compile(r"connection|network|timed? ?out|ECONN|fetch failed", re.I)


def classify(signal):
    """signal: {"error", "status", "text"} or None (nothing was reported)."""
    if signal is None:
        return None
    error, text = signal.get("error"), str(signal.get("text", ""))
    if signal.get("status") in (403, None) and OWN_LIMIT in text:       # the hook gives no status
        return PROJECT_LIMIT                    # the account is fine: signing in again would not help
    if error == "rate_limit":
        return QUOTA_EXHAUSTED if USAGE_LIMIT.search(text) else RATE_LIMITED
    if error == "server_error":
        return NETWORK_ERROR if CONNECTION.search(text) else PROVIDER_UNAVAILABLE
    return BY_ERROR.get(error, UNKNOWN)


def epoch(stamp):
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0
