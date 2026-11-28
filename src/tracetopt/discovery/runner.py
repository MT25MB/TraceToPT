"""Subprocess boundary for all host-network commands.

Every function that touches the operating system takes a ``CommandRunner``.
Tests inject a fake runner and therefore never execute a real command.
"""

from __future__ import annotations

import platform
import subprocess
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class CommandResult:
    """Normalised result of one external command."""

    stdout: str = ""
    stderr: str = ""
    returncode: int = 0

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class CommandRunner:
    """Run a read-only host command with a bounded timeout."""

    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout

    def run(self, argv: Sequence[str]) -> CommandResult:
        args = list(argv)
        try:
            proc = subprocess.run(  # noqa: S603 - argv is built locally, never from a shell
                args,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            return CommandResult(stderr=f"command not found: {exc}", returncode=127)
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or ""
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            err = exc.stderr or ""
            if isinstance(err, bytes):
                err = err.decode("utf-8", "replace")
            return CommandResult(
                stdout=out,
                stderr=err + f"\ncommand timed out after {self.timeout}s",
                returncode=124,
            )
        except OSError as exc:  # pragma: no cover - defensive for unusual hosts
            return CommandResult(stderr=str(exc), returncode=126)
        return CommandResult(stdout=proc.stdout or "", stderr=proc.stderr or "", returncode=proc.returncode)


def host_platform() -> str:
    """Return a lower-case platform token used to select command syntax."""

    return platform.system().lower()


def default_runner(timeout: float = 5.0) -> CommandRunner:
    return CommandRunner(timeout=timeout)
