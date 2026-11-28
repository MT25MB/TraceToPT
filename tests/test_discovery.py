from __future__ import annotations

import json

from tests.conftest import IP_ADDR, IP_NEIGH, IP_ROUTE, TRACE_EXTERNAL, FakeRunner
from tracetopt.discovery import discover
from tracetopt.discovery.arp import _parse_arp_a, _parse_neigh_json
from tracetopt.discovery.interfaces import (
    _parse_ip_addr_json,
    _parse_ipconfig,
    interface_netmask,
)
from tracetopt.discovery.routes import (
    _parse_ip_route_json,
    _parse_route_print,
    default_gateway,
)
from tracetopt.discovery.runner import CommandResult
from tracetopt.discovery.traceroute import _parse_traceroute, trace_one


def test_parse_ip_addr_json_filters_ipv4_and_mac():
    interfaces = _parse_ip_addr_json(IP_ADDR)
    assert [i.name for i in interfaces] == ["lo", "eth0"]
    assert interfaces[1].addresses == ["192.168.1.10/24"]
    assert interfaces[1].mac == "00:0c:29:aa:bb:cc"
    assert interfaces[0].mac is None
    assert interface_netmask(interfaces[1]) == "255.255.255.0"


def test_parse_ipconfig_windows_style():
    text = (
        "Windows IP Configuration\n\n"
        "Ethernet adapter Ethernet:\n\n"
        "   Physical Address. . . . . . . . . : 00-1B-21-11-22-33\n"
        "   IPv4 Address. . . . . . . . . . . : 192.168.1.10\n"
        "   Subnet Mask . . . . . . . . . . . : 255.255.255.0\n"
    )
    interfaces = _parse_ipconfig(text)
    assert len(interfaces) == 1
    assert interfaces[0].addresses == ["192.168.1.10/24"]
    assert interfaces[0].mac == "00:1b:21:11:22:33"


def test_ip_route_json_ignores_zero_gateway():
    payload = [
        {
            "dst": "192.0.2.0/24",
            "gateway": "0.0.0.0",
            "dev": "eth0",
            "metric": 0,
            "protocol": "kernel",
            "scope": "link",
        }
    ]
    routes = _parse_ip_route_json(json.dumps(payload))
    assert len(routes) == 1
    assert routes[0].via is None


def test_parse_routes_and_default_gateway():
    routes = _parse_ip_route_json(IP_ROUTE)
    assert len(routes) == 3
    gateway = default_gateway(routes)
    assert gateway is not None and gateway.via == "192.168.1.1"


def test_parse_windows_route_print():
    text = (
        "Active Routes:\n"
        "Network Destination        Netmask          Gateway       Interface  Metric\n"
        "          0.0.0.0          0.0.0.0      192.168.1.1   192.168.1.10     25\n"
        "     192.168.1.0    255.255.255.0         On-link    192.168.1.10    281\n"
    )
    routes = _parse_route_print(text)
    assert routes[0].destination == "0.0.0.0/0"
    assert routes[0].via == "192.168.1.1"
    assert routes[1].via is None


def test_parse_neighbours_skips_incomplete():
    neighbors = _parse_neigh_json(IP_NEIGH)
    assert len(neighbors) == 3
    assert all(n.mac != "00:00:00:00:00:00" for n in neighbors)


def test_parse_windows_arp_a():
    text = (
        "Interface: 192.168.1.10 --- 0x4\n"
        "  Internet Address      Physical Address      Type\n"
        "  192.168.1.1           00-1b-21-11-22-33     dynamic\n"
    )
    neighbors = _parse_arp_a(text)
    assert neighbors[0].ipv4 == "192.168.1.1"
    assert neighbors[0].mac == "00:1b:21:11:22:33"
    assert neighbors[0].dev == "192.168.1.10"


def test_parse_traceroute_records_unnumbered_hops():
    hops = _parse_traceroute(TRACE_EXTERNAL, 8)
    assert [h.ttl for h in hops] == [1, 2, 3, 4]
    assert hops[2].address is None
    assert hops[3].address == "8.8.8.8"
    assert hops[3].rtt_ms == 12.3


def test_trace_one_reports_command_failure():
    runner = FakeRunner()
    result = trace_one(runner, "192.0.2.1", platform_token="linux")
    assert not result.completed
    assert result.hops == []
    assert "UNMOCKED" in (result.error or "")


def test_discover_uses_only_fake_runner(observations, fake_runner):
    assert observations.host.hostname == "lab-host"
    assert len(observations.interfaces) == 2
    assert len(observations.routes) == 3
    assert len(observations.neighbors) == 3
    assert [t.target for t in observations.traces] == ["192.168.1.1", "8.8.8.8"]
    assert observations.traces[0].completed
    assert observations.traces[1].completed
    assert all("UNMOCKED" not in w for w in observations.warnings)
    assert all(call[0] in {"ip", "traceroute"} for call in fake_runner.calls)


def test_discover_skip_traces_avoids_traceroute_commands(fake_runner):
    observations = discover(
        fake_runner,
        targets=["8.8.8.8"],
        platform_token="linux",
        hostname="lab-host",
        skip_traces=True,
    )
    assert observations.traces == []
    assert any("Traceroute skipped" in w for w in observations.warnings)
    assert all(call[0] != "traceroute" for call in fake_runner.calls)


def test_discover_windows_commands_use_windows_syntax():
    runner = FakeRunner(
        {
            "ipconfig /all": CommandResult(stdout=""),
            "route print -4": CommandResult(stdout=""),
            "arp -a": CommandResult(stdout=""),
            "tracert -d -w 1000 -h 8 192.0.2.1": CommandResult(stdout=""),
        }
    )
    observations = discover(runner, targets=["192.0.2.1"], platform_token="windows", hostname="win-host")
    assert observations.host.platform == "windows"
    assert len(observations.warnings) >= 3
