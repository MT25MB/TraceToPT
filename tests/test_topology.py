from __future__ import annotations

import ipaddress
import json
from pathlib import Path

from tracetopt.models import HostInfo, Interface, Neighbor, Observations, Route, TraceHop, TraceResult
from tracetopt.topology import (
    build_topology,
    find_node_by_address,
    node_id_from_ip,
    node_id_from_mac,
    validate_topology_schema,
)


def test_topology_structure_is_deterministic(topology, observations):
    assert topology["schema_version"] == "1.0"
    assert topology["generated_at"] == "2026-01-01T00:00:00+00:00"
    assert validate_topology_schema(topology) == []
    assert [n["id"] for n in topology["nodes"]] == sorted(n["id"] for n in topology["nodes"])
    assert [l["id"] for l in topology["links"]] == sorted(l["id"] for l in topology["links"])
    rebuilt = build_topology(observations, generated_at="2026-01-01T00:00:00+00:00")
    assert json.dumps(topology, sort_keys=True) == json.dumps(rebuilt, sort_keys=True)


def test_local_node_is_high_confidence(topology):
    local = next(n for n in topology["nodes"] if n["id"] == "node_local")
    assert local["role"] == "host"
    assert local["confidence"]["level"] == "high"
    assert local["confidence"]["score"] == 1.0
    assert "192.168.1.10/24" in local["addresses"]
    assert local["mac"] == "00:0c:29:aa:bb:cc"


def test_gateway_role_and_pt_mapping(topology):
    gateway = next(n for n in topology["nodes"] if n["role"] == "gateway")
    assert gateway["addresses"] == ["192.168.1.1"]
    assert gateway["confidence"]["score"] >= 0.95
    assert gateway["pt_mapping"]["device_type"] == "router"
    assert gateway["pt_mapping"]["pt_model"] == "2911"
    assert gateway["pt_mapping"]["interface_hint"] == "GigabitEthernet0/0"
    assert gateway["pt_mapping"]["simulation_only"] is True
    assert gateway["vendor_hint"]["vendor"] == "Cisco Systems"


def test_hop_and_neighbour_nodes_present(topology):
    roles = {n["role"] for n in topology["nodes"]}
    assert {"host", "gateway", "l2_neighbor", "route_next_hop", "l3_hop"} <= roles
    hop = next(n for n in topology["nodes"] if n["role"] == "l3_hop")
    assert hop["confidence"]["level"] == "low"
    assert "unverified" in " ".join(hop["confidence"]["reasons"])


def test_links_have_confidence_and_evidence(topology):
    assert topology["summary"]["link_count"] == len(topology["links"])
    for link in topology["links"]:
        assert link["evidence"]
        assert 0 <= link["confidence"]["score"] <= 1
        assert link["confidence"]["reasons"]
    assert find_node_by_address(topology, "192.168.1.1") is not None


def test_unknown_hop_gets_placeholder_device_type():
    observations = Observations(
        host=HostInfo(hostname="h", platform="linux", python_version="3.11"),
        interfaces=[Interface(name="eth0", addresses=["192.0.2.10/24"], mac="02:00:00:00:00:01")],
        routes=[],
        neighbors=[],
        traces=[
            TraceResult(
                target="198.51.100.1",
                hops=[TraceHop(ttl=1, address="198.51.100.1", rtt_ms=1.0)],
                completed=True,
            )
        ],
    )
    result = build_topology(observations, generated_at="fixed")
    hop = next(n for n in result["nodes"] if n["role"] == "l3_hop")
    assert hop["pt_mapping"]["device_type"] == "router"
    assert hop["pt_mapping"]["pt_model"] == "2911"


def test_missing_gateway_is_recorded():
    observations = Observations(
        host=HostInfo(hostname="h", platform="linux", python_version="3.11"),
        interfaces=[Interface(name="eth0", addresses=["192.0.2.10/24"], mac=None)],
        routes=[Route(destination="192.0.2.0/24", dev="eth0")],
        neighbors=[Neighbor(ipv4="192.0.2.1", mac="00:1a:4b:00:00:01", state="STALE")],
    )
    result = build_topology(observations, generated_at="fixed")
    assert not any(n["role"] == "gateway" for n in result["nodes"])
    assert any("default gateway" in w for w in result["warnings"])


def test_node_id_helpers_are_stable():
    assert node_id_from_mac("00:1B:21:11:22:33") == "node_mac_001b21112233"
    assert node_id_from_ip("192.168.1.1") == "node_ip_192_168_1_1"


def test_sample_fixture_is_anonymized_and_matches_site_copy():
    root = Path(__file__).resolve().parents[1]
    example = json.loads((root / "examples" / "sample_topology.json").read_text(encoding="utf-8"))
    site_copy = json.loads((root / "site" / "sample_topology.json").read_text(encoding="utf-8"))
    assert example == site_copy
    assert validate_topology_schema(example) == []
    doc_ranges = [
        ipaddress.IPv4Network("192.0.2.0/24"),
        ipaddress.IPv4Network("198.51.100.0/24"),
        ipaddress.IPv4Network("203.0.113.0/24"),
    ]
    for node in example["nodes"]:
        for address in node.get("addresses") or []:
            ip = ipaddress.IPv4Address(address.split("/", 1)[0])
            assert ip.is_private or any(ip in network for network in doc_ranges)
    local = next(node for node in example["nodes"] if node["id"] == "node_local")
    assert local["mac"].startswith("02:")


def test_schema_validation_detects_duplicate_ids(topology):
    broken = json.loads(json.dumps(topology))
    broken["nodes"].append(dict(broken["nodes"][0]))
    assert any("duplicate node ids" in e for e in validate_topology_schema(broken))
