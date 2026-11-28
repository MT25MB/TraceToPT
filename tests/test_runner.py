from __future__ import annotations

import sys

from tracetopt.discovery.runner import CommandResult, CommandRunner


def test_command_result_ok_property():
    assert CommandResult(stdout="ok").ok is True
    assert CommandResult(returncode=1).ok is False


def test_command_runner_executes_local_command_without_network():
    runner = CommandRunner(timeout=5.0)
    result = runner.run([sys.executable, "-c", "print('tracetopt')"])
    assert result.ok
    assert "tracetopt" in result.stdout


def test_command_runner_handles_missing_binary():
    runner = CommandRunner(timeout=1.0)
    result = runner.run(["tracetopt-command-that-does-not-exist-12345"])
    assert result.returncode == 127
    assert "command not found" in result.stderr
