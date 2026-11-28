"""Shared fixtures. No test in this suite touches a live network."""

from __future__ import annotations

import json

import pytest

from tracetopt.discovery import discover
from tracetopt.discovery.runner import CommandResult
from tracetopt.models import Observations
from tracetopt.topology import build_topology


class FakeRunner:
    """Return canned output for exact command strings.

    Any unregistered command fails loudly, which makes accidental live access
    in tests impossible.
    """

    def __init__(self, responses: dict[str, CommandResult] | None = None) -> None:
        self.responses = dict(responses or {})
        self.calls: list[list[str]] = []

    def register(self, argv: list[str], result: CommandResult) -> None:
        self.responses[" ".join(argv)] = result

    def run(self, argv) -> CommandResult:
        key = " ".join(argv)
        self.calls.append(list(argv))
        if key not in self.responses:
            return CommandResult(stderr=f"UNMOCKED COMMAND: {key}", returncode=127)
        return self.responses[key]


IP_ADDR = json.dumps(
    [
        {
            "ifname": "lo",
            "address": "00:00:00:00:00:00",
            "mtu": 65536,
            "operstate": "UNKNOWN",
            "addr_info": [
                {"family": "inet", "local": "127.0.0.1", "prefixlen": 8},
                {"family": "inet6", "local": "::1", "prefixlen": 128},
            ],
        },
        {
            "ifname": "eth0",
            "address": "00:0C:29:AA:BB:CC",
            "mtu": 1500,
            "operstate": "UP",
            "addr_info": [
                {"family": "inet", "local": "192.168.1.10", "prefixlen": 24},
                {"family": "inet6", "local": "fe80::1", "prefixlen": 64},
            ],
        },
    ]
)

IP_ROUTE = json.dumps(
    [
        {
            "dst": "0.0.0.0/0",
            "gateway": "192.168.1.1",
            "dev": "eth0",
            "metric": 100,
            "protocol": "static",
            "scope": "global",
        },
        {
            "dst": "192.168.1.0/24",
            "dev": "eth0",
            "metric": 0,
            "protocol": "kernel",
            "scope": "link",
        },
        {
            "dst": "10.10.10.0/24",
            "gateway": "192.168.1.254",
            "dev": "eth0",
            "metric": 0,
            "protocol": "static",
            "scope": "global",
        },
    ]
)

IP_NEIGH = json.dumps(
    [
        {"ip": "192.168.1.1", "mac": "00:1B:21:11:22:33", "dev": "eth0", "state": "REACHABLE"},
        {"ip": "192.168.1.50", "mac": "00:1A:4B:44:55:66", "dev": "eth0", "state": "STALE"},
        {"ip": "192.168.1.254", "mac": "00:1E:13:AA:BB:CC", "dev": "eth0", "state": "REACHABLE"},
        {"ip": "192.168.1.99", "mac": "00:00:00:00:00:00", "dev": "eth0", "state": "INCOMPLETE"},
    ]
)

TRACE_GATEWAY = """ 1  192.168.1.1  1.123 ms  1.045 ms  1.011 ms
"""

TRACE_EXTERNAL = """ 1  192.168.1.1  1.200 ms  1.100 ms  1.050 ms
 2  10.0.0.1  4.500 ms  4.300 ms  4.200 ms
 3  * * *
 4  8.8.8.8  12.300 ms  12.100 ms  12.000 ms
"""


@pytest.fixture
def fake_runner() -> FakeRunner:
    runner = FakeRunner(
        {
            "ip -j -4 addr show": CommandResult(stdout=IP_ADDR),
            "ip -j -4 route show": CommandResult(stdout=IP_ROUTE),
            "ip -j -4 neigh show": CommandResult(stdout=IP_NEIGH),
            "traceroute -n -w 1 -q 1 -m 8 192.168.1.1": CommandResult(stdout=TRACE_GATEWAY),
            "traceroute -n -w 1 -q 1 -m 8 8.8.8.8": CommandResult(stdout=TRACE_EXTERNAL),
        }
    )
    # Bounded ICMP probes: everything answers except 10.0.0.1.
    for address in ("192.168.1.1", "192.168.1.50", "192.168.1.254", "10.10.10.10", "8.8.8.8"):
        runner.register(
            ["ping", "-c", "1", "-W", "1", address],
            CommandResult(stdout=f"64 bytes from {address}: icmp_seq=1 ttl=64 time=1.0 ms"),
        )
    runner.register(
        ["ping", "-c", "1", "-W", "1", "10.0.0.1"],
        CommandResult(stdout="1 packets transmitted, 0 received, 100% packet loss", returncode=1),
    )
    return runner


@pytest.fixture
def observations(fake_runner: FakeRunner) -> Observations:
    return discover(
        runner=fake_runner,
        targets=["8.8.8.8"],
        platform_token="linux",
        hostname="lab-host",
    )


@pytest.fixture
def topology(observations: Observations) -> dict:
    return build_topology(
        observations,
        generated_at="2026-01-01T00:00:00+00:00",
    )
