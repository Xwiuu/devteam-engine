"""The only thing the core knows about terminals. A second backend means a second implementation of this."""
from typing import Protocol


class Runtime(Protocol):
    def ensure(self) -> None:
        """A session for this project exists (create or discover, never duplicate)."""

    def panes(self) -> dict:
        """{unit name: visual state} of the panes this project created. Informative only."""

    def open(self, name: str, row: str, argv: list, env: dict, cwd) -> None:
        """New pane in row top|workers|bottom running argv with env; returns once the process exists."""

    def close(self, name: str) -> None:
        """Remove the pane. Idempotent; not proof that its processes ended."""

    def read(self, name: str) -> str: ...
    def attach_command(self) -> list: ...
    def diagnostics(self) -> dict: ...
    def shutdown(self) -> None: ...
