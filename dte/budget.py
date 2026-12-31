"""Execution limits the owner sets. They are read on every pass, so a change applies at once."""
import json
from pathlib import Path

KEYS = ("task_output_tokens", "execution_output_tokens", "sprint_output_tokens", "task_minutes", "max_crashes",
        "max_failovers")


def load(state):
    """A broken file raises: it must not silently lift a limit."""
    try:
        return json.loads((Path(state) / "budgets.json").read_text())
    except FileNotFoundError:
        return {}


def save(state, key, value):
    """value None removes the limit."""
    if key not in KEYS:
        raise ValueError(f"budget is one of {', '.join(KEYS)}")
    if value is not None and value < 0:
        raise ValueError("a budget is not negative")
    current = {k: v for k, v in load(state).items() if k != key}
    if value is not None:
        current[key] = value
    tmp = Path(state) / "budgets.tmp"
    tmp.write_text(json.dumps(current))
    tmp.replace(Path(state) / "budgets.json")
