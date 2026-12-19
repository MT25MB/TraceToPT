"""Bounded traceroute discovery (read-only).

Traceroute is an active probe but it only sends a small, bounded number of
packets.  It is intentionally limited to ``MAX_HOPS`` hops and a short timeout
so the tool stays predictable on a live network.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable

from ..models import TraceHop, TraceResult
from .runner import CommandRunner, host_platform

MAX_HOPS = 8
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_RTT = re.compile(r"(\d+(?:\.\d+)?)\s*ms")


def _valid_ipv4(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
        return True
    except ValueError:
        return False


def _parse_traceroute(stdout: str, max_hops: int) -> list[TraceHop]:
    hops: list[TraceHop] = []
    for line in stdout.splitlines():
        match = re.match(r"^\s*(\d+)\s+(.*)$", line)
        if not match:
            continue
        ttl = int(match.group(1))
        if ttl < 1 or ttl > max_hops:
            continue
        body = match.group(2)
        addresses = [ip for ip in _IPV4.findall(body) if _valid_ipv4(ip)]
        rtt_match = _RTT.search(body)
        rtt = float(rtt_match.group(1)) if rtt_match else None
        hops.append(
            TraceHop(
                ttl=ttl,
                address=addresses[0] if addresses else None,
                rtt_ms=rtt,
                name=None,  # numeric mode is used on both platforms
            )
        )
    return hops


def _trace_command(os_name: str, target: str, max_hops: int) -> list[str]:
    if os_name == "windows":
        return ["tracert", "-d", "-w", "1000", "-h", str(max_hops), target]
    return ["traceroute", "-n", "-w", "1", "-q", "1", "-m", str(max_hops), target]


def trace_one(
    runner: CommandRunner,
    target: str,
    max_hops: int = MAX_HOPS,
    platform_token: str | None = None,
) -> TraceResult:
    """Run one bounded traceroute and parse its hop list."""

    max_hops = max(1, min(int(max_hops), MAX_HOPS))
    target = (target or "").strip()
    if not target or target.startswith("-") or any(char.isspace() for char in target):
        # Block option injection such as "--help" into the traceroute argv.
        return TraceResult(
            target=target,
            hops=[],
            completed=False,
            command=None,
            error=f"invalid traceroute target: {target!r}",
        )
    os_name = platform_token or host_platform()
    argv = _trace_command(os_name, target, max_hops)
    result = runner.run(argv)
    command = " ".join(argv)

    if not result.ok and not result.stdout.strip():
        return TraceResult(
            target=target,
            hops=[],
            completed=False,
            command=command,
            error=result.stderr.strip() or f"exit code {result.returncode}",
        )

    hops = _parse_traceroute(result.stdout, max_hops)
    # A completed trace reaches the target; missing targets are expected on
    # networks that filter ICMP, so this is a signal, not an error.
    completed = bool(hops) and target in [hop.address for hop in hops if hop.address]
    return TraceResult(
        target=target,
        hops=hops,
        completed=completed,
        command=command,
        error=None if result.ok else (result.stderr.strip() or f"exit code {result.returncode}"),
    )


def discover_traces(
    runner: CommandRunner,
    targets: Iterable[str],
    max_hops: int = MAX_HOPS,
    platform_token: str | None = None,
) -> list[TraceResult]:
    results: list[TraceResult] = []
    seen: set[str] = set()
    for target in targets:
        if target in seen:
            continue
        seen.add(target)
        results.append(trace_one(runner, target, max_hops, platform_token))
    return results


__all__ = ["MAX_HOPS", "_parse_traceroute", "discover_traces", "trace_one"]
