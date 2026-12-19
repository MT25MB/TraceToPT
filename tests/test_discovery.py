from __future__ import annotations

import json

from tests.conftest import IP_ADDR, IP_NEIGH, IP_ROUTE, TRACE_EXTERNAL, FakeRunner
from tracetopt.discovery import discover
from tracetopt.discovery.arp import (
    _parse_arp_a,
    _parse_neigh_json,
)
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


def test_normalise_mac_accepts_single_digit_octets():
    from tracetopt.discovery.arp import normalise_mac

    assert normalise_mac("0:1b:21:a:b:c") == "00:1b:21:0a:0b:0c"
    assert normalise_mac("00-1B-21-AA-BB-CC") == "00:1b:21:aa:bb:cc"


def test_normalise_mac_rejects_overlong_values():
    from tracetopt.discovery.arp import normalise_mac

    assert normalise_mac("00:1b:21:aa:bb:cc:dd") is None
    assert normalise_mac("000:1b:21:aa:bb:cc") is None


def test_parse_arp_a_macos_format():
    text = (
        "? (192.168.1.1) at 0:1b:21:aa:bb:cc on en0 ifscope [ethernet]\n"
        "? (192.168.1.50) at (incomplete) on en0 ifscope [ethernet]\n"
        "? (192.168.1.60) at 0:1a:4b:aa:bb:2 on en0 ifscope [ethernet]\n"
    )
    neighbors = _parse_arp_a(text)
    assert [n.ipv4 for n in neighbors] == ["192.168.1.1", "192.168.1.60"]
    assert neighbors[0].mac == "00:1b:21:aa:bb:cc"
    assert neighbors[0].dev == "en0"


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


def test_parse_traceroute_windows_lt_one_ms_and_timeouts():
    text = (
        "  1    <1 ms    <1 ms    <1 ms  192.168.1.1\n"
        "  2     *        *        *     Request timed out.\n"
        "  3     9 ms     8 ms     9 ms  10.0.0.1\n"
    )
    hops = _parse_traceroute(text, 8)
    assert [hop.address for hop in hops] == ["192.168.1.1", None, "10.0.0.1"]
    assert hops[0].rtt_ms is not None and hops[0].rtt_ms >= 0
    assert hops[1].rtt_ms is None


def test_parse_traceroute_records_unnumbered_hops():
    hops = _parse_traceroute(TRACE_EXTERNAL, 8)
    assert [h.ttl for h in hops] == [1, 2, 3, 4]
    assert hops[2].address is None
    assert hops[3].address == "8.8.8.8"
    assert hops[3].rtt_ms == 12.3


def test_trace_one_rejects_option_like_target():
    runner = FakeRunner(
        {"traceroute -n -w 1 -q 1 -m 8 --help": CommandResult(stdout="usage")}
    )
    result = trace_one(runner, "--help", platform_token="linux")
    assert result.hops == []
    assert result.error
    assert runner.calls == []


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


def test_discover_macos_interfaces_routes_and_neighbors():
    ifconfig = (
        "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
        "\tinet 127.0.0.1 netmask 0xff000000\n"
        "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
        "\tether 0:1b:21:aa:bb:cc\n"
        "\tinet 192.168.1.10 netmask 0xffffff00 broadcast 192.168.1.255\n"
    )
    netstat = (
        "Routing tables\n\nInternet:\n"
        "Destination        Gateway            Flags        Netif Expire\n"
        "default            192.168.1.1        UGg           en0\n"
        "192.168.1.0/24     link#4             UCS           en0      !\n"
    )
    arp = "? (192.168.1.1) at 0:1b:21:aa:bb:cc on en0 ifscope [ethernet]\n"
    runner = FakeRunner(
        {
            "ifconfig": CommandResult(stdout=ifconfig),
            "netstat -rn -f inet": CommandResult(stdout=netstat),
            "arp -a": CommandResult(stdout=arp),
            "traceroute -n -w 1 -q 1 -m 8 192.168.1.1": CommandResult(stdout=""),
        }
    )
    observations = discover(runner, platform_token="darwin", hostname="mac-host")
    assert [i.name for i in observations.interfaces] == ["lo0", "en0"]
    assert observations.interfaces[1].addresses == ["192.168.1.10/24"]
    assert observations.interfaces[1].mac == "00:1b:21:aa:bb:cc"
    gateway = default_gateway(observations.routes)
    assert gateway and gateway.via == "192.168.1.1" and gateway.dev == "en0"
    assert len(observations.neighbors) == 1
    assert observations.neighbors[0].dev == "en0"
    assert all(call[0] != "ip" for call in runner.calls)


def test_wsl2_neighbor_state_list_is_parsed():
    payload = [
        {
            "ip": "172.28.64.1",
            "mac": "00:15:5d:aa:bb:cc",
            "dev": "eth0",
            "state": ["REACHABLE", "STALE"],
        }
    ]
    neighbors = _parse_neigh_json(json.dumps(payload))
    assert len(neighbors) == 1
    assert neighbors[0].ipv4 == "172.28.64.1"
    assert neighbors[0].state == "REACHABLE"
