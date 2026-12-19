from __future__ import annotations

import copy
import json

from tests.conftest import FakeRunner
from tracetopt.discovery.runner import CommandResult
from tracetopt.validation import ping_address, validate_topology


def test_offline_validation_skips_ping(topology, fake_runner):
    runner = FakeRunner({})
    report = validate_topology(topology, runner=runner, perform_reachability=False)
    assert not report.reachability
    assert any(c.name == "reachability" and c.status == "skip" for c in report.checks)
    assert not runner.calls


def test_live_validation_uses_fake_ping(topology, fake_runner):
    report = validate_topology(topology, runner=fake_runner, platform_token="linux")
    assert report.reachability
    assert report.reachability["192.168.1.1"]["reachable"] is True
    assert report.reachability["10.0.0.1"]["reachable"] is False
    kinds = {item["kind"] for item in report.discrepancies}
    assert "reachability_failed" in kinds
    assert all(call[0] == "ping" for call in fake_runner.calls if call[0] == "ping")


def test_ping_address_normalises_failure():
    runner = FakeRunner(
        {
            "ping -c 1 -W 1 192.0.2.1": CommandResult(
                stdout="100% packet loss", returncode=1
            )
        }
    )
    result = ping_address(runner, "192.0.2.1", "linux")
    assert result["reachable"] is False
    assert "100%" in result["output_excerpt"]


def test_validation_detects_dangling_links_and_missing_next_hops(topology):
    broken = copy.deepcopy(topology)
    broken["links"][0]["target"] = "node_does_not_exist"
    broken["source"]["routes"].append(
        {
            "destination": "172.16.0.0/16",
            "via": "192.0.2.254",
            "dev": "ghost0",
            "metric": 0,
        }
    )
    report = validate_topology(broken, perform_reachability=False)
    kinds = {item["kind"] for item in report.discrepancies}
    assert "route_next_hop_missing" in kinds
    assert "route_device_missing" in kinds
    assert any("dangling" in c.detail for c in report.checks)


def _node(node_id, address=None, role="host", score=1.0, level="high"):
    return {
        "id": node_id,
        "label": node_id,
        "role": role,
        "addresses": [address] if address else [],
        "mac": None,
        "evidence": [],
        "vendor_hint": {},
        "confidence": {"score": score, "level": level, "reasons": []},
        "pt_mapping": {"device_type": "pc", "pt_model": "PC-PT"},
    }


def _graph(nodes, links=(), routes=(), interfaces=(), traces=(), trace_hops=()):
    return {
        "schema_version": "1.0",
        "nodes": list(nodes),
        "links": list(links),
        "warnings": [],
        "source": {
            "host": {},
            "interfaces": list(interfaces),
            "routes": list(routes),
            "traces": list(traces),
            "trace_hops": list(trace_hops),
        },
    }


def test_default_gateway_via_missing_from_graph_is_a_discrepancy():
    graph = _graph(
        [_node("node_local", "192.0.2.10/24")],
        routes=[{"destination": "0.0.0.0/0", "via": "192.0.2.1", "dev": "eth0", "metric": 10}],
        interfaces=[{"name": "eth0"}],
    )
    report = validate_topology(graph, perform_reachability=False)
    check = next(c for c in report.checks if c.name == "default_gateway")
    assert check.status == "warn"
    assert any(d["kind"] == "gateway_missing" for d in report.discrepancies)


def test_default_gateway_present_in_graph_passes():
    graph = _graph(
        [_node("node_local", "192.0.2.10/24"), _node("node_gw", "192.0.2.1", role="gateway", score=0.95)],
        routes=[{"destination": "0.0.0.0/0", "via": "192.0.2.1", "dev": "eth0", "metric": 10}],
        interfaces=[{"name": "eth0"}],
    )
    report = validate_topology(graph, perform_reachability=False)
    assert next(c for c in report.checks if c.name == "default_gateway").status == "pass"
    assert not any(d["kind"] == "gateway_missing" for d in report.discrepancies)


def test_default_route_without_next_hop_is_reported():
    graph = _graph(
        [_node("node_local", "192.0.2.10/24")],
        routes=[{"destination": "0.0.0.0/0", "via": None, "dev": "ppp0", "metric": 0}],
        interfaces=[{"name": "ppp0"}],
    )
    report = validate_topology(graph, perform_reachability=False)
    check = next(c for c in report.checks if c.name == "default_gateway")
    assert check.status == "warn"
    assert "no default route with a next hop" in check.detail
    assert not any(d["kind"] == "gateway_missing" for d in report.discrepancies)


def test_multiple_gateways_are_flagged():
    graph = _graph(
        [
            _node("node_local", "192.0.2.10/24"),
            _node("gw1", "192.0.2.1", role="gateway", score=0.9),
            _node("gw2", "192.0.2.2", role="gateway", score=0.9),
        ]
    )
    report = validate_topology(graph, perform_reachability=False)
    assert any(d["kind"] == "multiple_gateways" for d in report.discrepancies)


def test_reachability_skips_local_node_and_deduplicates_addresses():
    graph = _graph(
        [
            _node("node_local", "192.0.2.10/24"),
            _node("peer1", "192.0.2.20", role="l2_neighbor", score=0.8),
            _node("peer2", "192.0.2.20/24", role="l2_neighbor", score=0.8),
        ]
    )
    graph["nodes"][0]["id"] = "node_local"
    runner = FakeRunner({"ping -c 1 -W 1 192.0.2.20": CommandResult(stdout="1 received")})
    report = validate_topology(graph, runner=runner, platform_token="linux")
    assert list(report.reachability) == ["192.0.2.20"]
    assert len([c for c in runner.calls if c[0] == "ping"]) == 1


def test_ping_rejects_non_ipv4_argument_injection():
    runner = FakeRunner(
        {"ping -c 1 -W 1 --help": CommandResult(stdout="usage: ping", returncode=0)}
    )
    result = ping_address(runner, "--help", "linux")
    assert result["reachable"] is False
    assert "not an IPv4 address" in result["output_excerpt"]
    assert runner.calls == []


def test_validation_skips_probe_for_malformed_address():
    graph = {
        "schema_version": "1.0",
        "nodes": [
            {
                "id": "node_bad",
                "label": "bad",
                "role": "host",
                "addresses": ["-f"],
                "mac": None,
                "evidence": [],
                "vendor_hint": {},
                "confidence": {"score": 0.7, "level": "medium", "reasons": []},
                "pt_mapping": {"device_type": "pc", "pt_model": "PC-PT"},
            }
        ],
        "links": [],
        "source": {"host": {}, "interfaces": [], "routes": [], "traces": [], "trace_hops": []},
        "warnings": [],
    }
    runner = FakeRunner({})
    report = validate_topology(graph, runner=runner, platform_token="linux")
    assert runner.calls == []
    assert any(
        item["kind"] == "reachability_failed" and "not an IPv4 address" in item["detail"]
        for item in report.discrepancies
    )


def test_ping_macos_uses_millisecond_timeout():
    from tracetopt.validation import _ping_command

    assert _ping_command("darwin", "192.0.2.1") == ["ping", "-c", "1", "-W", "1000", "192.0.2.1"]
    assert _ping_command("linux", "192.0.2.1") == ["ping", "-c", "1", "-W", "1", "192.0.2.1"]
    assert _ping_command("windows", "192.0.2.1") == ["ping", "-n", "1", "-w", "1000", "192.0.2.1"]


def test_ping_address_macos_uses_fake_runner():
    runner = FakeRunner(
        {"ping -c 1 -W 1000 192.0.2.1": CommandResult(stdout="64 bytes from 192.0.2.1")}
    )
    result = ping_address(runner, "192.0.2.1", "darwin")
    assert result["reachable"] is True
    assert result["command"] == "ping -c 1 -W 1000 192.0.2.1"


def test_ping_windows_syntax_and_timeout_result():
    runner = FakeRunner(
        {
            "ping -n 1 -w 1000 192.0.2.1": CommandResult(
                stdout="", stderr="timed out", returncode=124
            )
        }
    )
    result = ping_address(runner, "192.0.2.1", "windows")
    assert result["command"] == "ping -n 1 -w 1000 192.0.2.1"
    assert result["reachable"] is False
    assert result["returncode"] == 124
    assert result["output_excerpt"] == "timed out"


def test_validation_of_empty_graph_is_structurally_valid():
    report = validate_topology(_graph([]), perform_reachability=False)
    statuses = {c.name: c.status for c in report.checks}
    assert statuses["schema"] == "pass"
    assert statuses["graph_links"] == "pass"
    assert statuses["graph_self_loops"] == "pass"
    assert statuses["reachability"] == "skip"
    # No routes means the gateway check reports the absence rather than failing.
    assert statuses["default_gateway"] == "warn"
    assert report.discrepancies == []


def test_trace_hop_not_in_graph_is_reported():
    graph = _graph(
        [_node("node_local", "192.0.2.10/24")],
        traces=[{"target": "198.51.100.1", "completed": False}],
        trace_hops=[{"target": "198.51.100.1", "hops": [{"ttl": 1, "address": "192.0.2.1"}]}],
    )
    report = validate_topology(graph, perform_reachability=False)
    assert any(d["kind"] == "traceroute_hop_missing" for d in report.discrepancies)
    assert next(c for c in report.checks if c.name == "traceroute_continuity").status == "warn"


def test_validation_serialises_to_json(topology):
    report = validate_topology(topology, perform_reachability=False)
    payload = report.to_dict()
    assert payload["schema_version"] == "1.0"
    assert isinstance(json.loads(json.dumps(payload)), dict)
    assert payload["summary"]["discrepancies"] == len(payload["discrepancies"])
