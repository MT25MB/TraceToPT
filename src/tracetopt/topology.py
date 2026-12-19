"""Turn raw observations into a structured, confidence-scored topology graph.

The graph is deliberately conservative: evidence is recorded explicitly and
each node/link carries a confidence score with human-readable reasons.  Nothing
in this module performs network I/O.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from .discovery.oui import BUNDLED_OUI, OuiEntry, lookup_oui
from .discovery.routes import default_gateway
from .models import (
    Interface,
    Neighbor,
    Observations,
    OuiHint,
    TraceResult,
    confidence,
)

SCHEMA_VERSION = "1.0"

_PT_MODELS: dict[str, str] = {
    "router": "2911",
    "switch": "2960-24TT",
    "pc": "PC-PT",
    "server": "Server-PT",
    "cloud": "Cloud-PT",
    "unknown": "PC-PT",
}

_PT_INTERFACES: dict[str, str] = {
    "router": "GigabitEthernet0/0",
    "switch": "FastEthernet0/1",
    "pc": "FastEthernet0",
    "server": "FastEthernet0",
    "cloud": "GigabitEthernet0/0",
    "unknown": "FastEthernet0",
}

_KNOWN_DEVICE_TYPES = set(_PT_MODELS)


def node_id_from_mac(mac: str) -> str:
    """Stable node identifier derived from a normalised MAC address."""

    return "node_mac_" + mac.replace(":", "").replace("-", "").lower()


def node_id_from_ip(ip: str) -> str:
    """Stable node identifier derived from an IPv4 address."""

    return "node_ip_" + ip.replace(".", "_")


LOCAL_NODE_ID = "node_local"


def _addresses_of(interfaces: list[Interface]) -> list[str]:
    addresses: list[str] = []
    for interface in interfaces:
        for address in interface.addresses:
            if address not in addresses:
                addresses.append(address)
    # Keep loopback addresses (they are real telemetry) but list them last so
    # the primary address shown in views and configs is the usable one.
    return sorted(addresses, key=lambda address: address.startswith("127."))


def _pt_mapping(
    role: str,
    device_type: str,
    rationale: list[str],
) -> dict[str, Any]:
    """Build the Packet Tracer mapping block for a node."""

    if device_type not in _KNOWN_DEVICE_TYPES:
        device_type = "unknown"
        rationale.append("device type could not be inferred; using a placeholder")
    return {
        "role": role,
        "device_type": device_type,
        "pt_model": _PT_MODELS[device_type],
        "interface_hint": _PT_INTERFACES[device_type],
        "rationale": rationale,
        "simulation_only": True,
    }


def _device_type_from_hint(
    role: str,
    oui_entry: OuiHint | None,
) -> tuple[str, list[str]]:
    if role in {"gateway", "route_next_hop", "l3_hop"}:
        return "router", [f"role '{role}' implies a layer-3 device"]
    if role == "host":
        return "pc", ["local host is represented as an end device in Packet Tracer"]
    if oui_entry is not None:
        hinted = oui_entry.device_type
        if not hinted:
            hinted = {
                "network-equipment": "switch",
                "server": "server",
                "virtual-machine": "server",
                "endpoint": "pc",
            }.get(oui_entry.role_hint or "")
        if hinted in _KNOWN_DEVICE_TYPES:
            return hinted, [f"OUI vendor '{oui_entry.vendor}' hints at {hinted}"]
    return "switch", ["no authoritative model data; defaulting an L2 neighbour to a switch"]


def _node(
    node_id: str,
    label: str,
    role: str,
    addresses: list[str],
    mac: str | None,
    score: float,
    reasons: list[str],
    oui_entry: OuiHint | None,
    evidence: set[str],
) -> dict[str, Any]:
    device_type, rationale = _device_type_from_hint(role, oui_entry)
    rationale.append("OUI hints are indicative only, not a device inventory")
    return {
        "id": node_id,
        "label": label,
        "role": role,
        "addresses": list(addresses),
        "mac": mac,
        "evidence": evidence,
        "vendor_hint": {
            "prefix": oui_entry.prefix if oui_entry else None,
            "vendor": oui_entry.vendor if oui_entry else None,
            "role_hint": oui_entry.role_hint if oui_entry else None,
            "device_type": oui_entry.device_type if oui_entry else None,
            "source": oui_entry.source if oui_entry else "bundled-sample",
        }
        if oui_entry
        else {
            "prefix": None,
            "vendor": None,
            "role_hint": None,
            "device_type": None,
            "source": "none",
        },
        "confidence": confidence(score, reasons),
        "pt_mapping": _pt_mapping(role, device_type, rationale),
        "_score": score,
    }


def _neighbor_for_ip(neighbors: list[Neighbor], ip: str) -> Neighbor | None:
    matches = [n for n in neighbors if n.ipv4 == ip]
    return matches[0] if matches else None


def _node_id_for_address(nodes: dict[str, dict[str, Any]], address: str) -> str | None:
    """Find an existing node that already carries an IPv4 address."""

    for node in nodes.values():
        for candidate in node.get("addresses") or []:
            if candidate.split("/", 1)[0] == address:
                return str(node["id"])
    return None


def _hop_evidence(trace: TraceResult, ttl: int) -> str:
    return f"traceroute:{trace.target}:ttl{ttl}"


def _merge_link(
    links: dict[tuple[str, str], dict[str, Any]],
    source: str,
    target: str,
    link_type: str,
    evidence: str,
    score: float,
) -> None:
    if source == target:
        return
    key = tuple(sorted((source, target)))
    existing = links.get(key)
    if existing is None:
        links[key] = {
            "id": f"link_{key[0]}__{key[1]}",
            "source": key[0],
            "target": key[1],
            "type": link_type,
            "evidence": {evidence},
            "_score": score,
        }
        return
    existing["evidence"].add(evidence)
    if link_type == "ethernet" and existing["type"] != "ethernet":
        existing["type"] = "ethernet"
    # Corroboration from an independent method raises confidence slightly.
    existing["_score"] = min(0.99, max(existing["_score"], score) + 0.02)


def build_topology(
    observations: Observations,
    generated_at: str | None = None,
    oui_table: dict[str, OuiEntry] | None = None,
) -> dict[str, Any]:
    """Build the topology document from discovery observations.

    ``generated_at`` is injectable so tests are deterministic.  ``oui_table``
    defaults to the bundled illustrative sample.
    """

    table = oui_table if oui_table is not None else BUNDLED_OUI
    nodes: dict[str, dict[str, Any]] = {}
    warnings: list[str] = list(observations.warnings)

    # 1. The observing host is the only node we can assert directly.
    local_mac = next((i.mac for i in observations.interfaces if i.mac), None)
    nodes[LOCAL_NODE_ID] = _node(
        node_id=LOCAL_NODE_ID,
        label=f"{observations.host.hostname} (local host)",
        role="host",
        addresses=_addresses_of(observations.interfaces),
        mac=local_mac,
        score=1.0,
        reasons=["observed directly through local interface enumeration"],
        oui_entry=lookup_oui(local_mac, table),
        evidence={"interface:local"},
    )

    # 2. Default gateway from the routing table.
    gateway_route = default_gateway(observations.routes)
    gateway_id: str | None = None
    if gateway_route and gateway_route.via:
        gateway_neighbor = _neighbor_for_ip(observations.neighbors, gateway_route.via)
        gateway_id = node_id_from_mac(gateway_neighbor.mac) if gateway_neighbor else node_id_from_ip(gateway_route.via)
        reasons = ["default route via next hop observed in routing table"]
        score = 0.90
        evidence = {"route:default"}
        if gateway_neighbor:
            reasons.append("next hop resolved in ARP/neighbour cache")
            score += 0.05
            evidence.add("arp")
        if gateway_id not in nodes:
            nodes[gateway_id] = _node(
                node_id=gateway_id,
                label=f"gateway {gateway_route.via}",
                role="gateway",
                addresses=[gateway_route.via],
                mac=gateway_neighbor.mac if gateway_neighbor else None,
                score=score,
                reasons=reasons,
                oui_entry=lookup_oui(gateway_neighbor.mac if gateway_neighbor else None, table),
                evidence=evidence,
            )
        else:
            existing = nodes[gateway_id]
            existing["evidence"].update(evidence)
    elif gateway_route and gateway_route.dev and not gateway_route.via:
        warnings.append(
            "A default route exists on " + gateway_route.dev + " but has no next-hop IP; "
            "gateway identity was not inferred."
        )
    else:
        warnings.append("No IPv4 default gateway was found; gateway node was not inferred.")

    # 3. Same-subnet neighbours from ARP.
    neighbor_ids: dict[str, str] = {}
    for neighbor in observations.neighbors:
        node_id = node_id_from_mac(neighbor.mac)
        neighbor_ids[neighbor.ipv4] = node_id
        oui = lookup_oui(neighbor.mac, table)
        reasons = ["resolved in ARP/neighbour cache (same broadcast domain)"]
        score = 0.75
        if oui.vendor:
            reasons.append(f"OUI suggests vendor {oui.vendor} ({oui.role_hint})")
            score += 0.07
        if neighbor.state and neighbor.state.upper() == "REACHABLE":
            reasons.append("neighbour state REACHABLE")
            score += 0.03
        if node_id in nodes:
            nodes[node_id]["evidence"].add("arp")
            if oui.vendor and oui.vendor not in str(nodes[node_id]["confidence"]["reasons"]):
                nodes[node_id]["confidence"]["reasons"].append(
                    f"OUI suggests vendor {oui.vendor} ({oui.role_hint})"
                )
                nodes[node_id]["_score"] = min(0.99, nodes[node_id]["_score"] + 0.07)
            continue
        nodes[node_id] = _node(
            node_id=node_id,
            label=f"neighbor {neighbor.ipv4}",
            role="l2_neighbor",
            addresses=[neighbor.ipv4],
            mac=neighbor.mac,
            score=score,
            reasons=reasons,
            oui_entry=oui,
            evidence={"arp"},
        )

    # 4. Other routing-table next hops (not yet represented).
    for route in observations.routes:
        if route.is_default or not route.via:
            continue
        node_id = _node_id_for_address(nodes, route.via)
        if node_id:
            nodes[node_id]["evidence"].add(f"route:{route.destination}")
            continue
        node_id = node_id_from_ip(route.via)
        nodes[node_id] = _node(
            node_id=node_id,
            label=f"next-hop {route.via}",
            role="route_next_hop",
            addresses=[route.via],
            mac=None,
            score=0.70,
            reasons=[f"next hop for {route.destination} observed in routing table"],
            oui_entry=None,
            evidence={f"route:{route.destination}"},
        )

    # 5. Traceroute hops.  A hop is only an IP observation unless corroborated.
    for trace in observations.traces:
        for hop in trace.hops:
            if not hop.address:
                continue
            evidence = _hop_evidence(trace, hop.ttl)
            node_id = _node_id_for_address(nodes, hop.address)
            if not node_id:
                node_id = node_id_from_ip(hop.address)
            if node_id in nodes:
                nodes[node_id]["evidence"].add(evidence)
                if nodes[node_id]["role"] == "l3_hop":
                    nodes[node_id]["_score"] = min(
                        0.99, nodes[node_id]["_score"] + 0.05
                    )
                    nodes[node_id]["confidence"]["reasons"].append(
                        f"corroborated by traceroute to {trace.target}"
                    )
                continue
            score = 0.55
            reasons = [
                f"IP observed at TTL {hop.ttl} during traceroute to {trace.target}",
                "device identity and vendor are unverified",
            ]
            if trace.completed and hop.address == trace.target:
                score += 0.05
                reasons.append("hop matches the traceroute destination")
            nodes[node_id] = _node(
                node_id=node_id,
                label=f"hop {hop.address}",
                role="l3_hop",
                addresses=[hop.address],
                mac=None,
                score=score,
                reasons=reasons,
                oui_entry=None,
                evidence={evidence},
            )
        unnumbered = sum(1 for hop in trace.hops if hop.address is None)
        if unnumbered:
            warnings.append(
                f"Traceroute to {trace.target} had {unnumbered} unnumbered hop(s); "
                "ICMP filtering or load balancing may hide intermediate routers."
            )
        if not trace.completed and trace.hops:
            warnings.append(
                f"Traceroute to {trace.target} did not reach the destination "
                "(filtering, NAT or routing changes may explain this)."
            )

    # 6. Links from the same evidence sources.
    links: dict[tuple[str, str], dict[str, Any]] = {}

    if gateway_id and gateway_id in nodes:
        gateway_confidence = nodes[gateway_id]["confidence"]["score"]
        _merge_link(
            links,
            LOCAL_NODE_ID,
            gateway_id,
            "ethernet" if "arp" in nodes[gateway_id]["evidence"] else "l3",
            "route:default",
            0.90 if gateway_confidence >= 0.90 else 0.85,
        )
        if "arp" in nodes[gateway_id]["evidence"]:
            _merge_link(links, LOCAL_NODE_ID, gateway_id, "ethernet", "arp", 0.90)

    for neighbor in observations.neighbors:
        node_id = neighbor_ids[neighbor.ipv4]
        _merge_link(links, LOCAL_NODE_ID, node_id, "ethernet", "arp", 0.80)

    for route in observations.routes:
        if route.is_default or not route.via:
            continue
        target_id = _node_id_for_address(nodes, route.via)
        if target_id:
            _merge_link(links, LOCAL_NODE_ID, target_id, "l3", f"route:{route.destination}", 0.70)

    for trace in observations.traces:
        numbered = [hop for hop in trace.hops if hop.address]
        # Skip gaps: a '*' hop breaks the observed chain.  We link only when
        # both TTLs were actually answered.
        for previous, current in itertools.pairwise(numbered):
            if current.ttl != previous.ttl + 1:
                continue
            source_id = _node_id_for_address(nodes, previous.address) or node_id_from_ip(previous.address)
            target_id = _node_id_for_address(nodes, current.address) or node_id_from_ip(current.address)
            if source_id in nodes and target_id in nodes:
                score = 0.55
                if nodes[source_id]["role"] != "l3_hop" or nodes[target_id]["role"] != "l3_hop":
                    score = 0.65
                _merge_link(
                    links,
                    source_id,
                    target_id,
                    "l3",
                    f"traceroute:{trace.target}:ttl{previous.ttl}->{current.ttl}",
                    score,
                )

    # 7. Finalise scores/levels and deterministic ordering.
    final_nodes: list[dict[str, Any]] = []
    for node in sorted(nodes.values(), key=lambda n: n["id"]):
        score = float(node.pop("_score"))
        node["evidence"] = sorted(node["evidence"])
        node["confidence"] = confidence(score, node["confidence"]["reasons"])
        final_nodes.append(node)

    final_links: list[dict[str, Any]] = []
    for link in sorted(links.values(), key=lambda l: l["id"]):
        score = float(link.pop("_score"))
        link["evidence"] = sorted(link["evidence"])
        link["confidence"] = confidence(score, [f"evidence: {e}" for e in link["evidence"]])
        final_links.append(link)

    if not final_links:
        warnings.append("No links could be inferred; the topology is a set of unconnected observations.")

    node_scores = [n["confidence"]["score"] for n in final_nodes]
    average = round(sum(node_scores) / len(node_scores), 2) if node_scores else 0.0

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "host": asdict(observations.host),
            "interfaces": [asdict(i) for i in observations.interfaces],
            "routes": [asdict(r) for r in observations.routes],
            "traces": [
                {
                    "target": t.target,
                    "completed": t.completed,
                    "command": t.command,
                    "error": t.error,
                }
                for t in observations.traces
            ],
            "trace_hops": [
                {
                    "target": t.target,
                    "hops": [asdict(hop) for hop in t.hops],
                }
                for t in observations.traces
            ],
        },
        "summary": {
            "node_count": len(final_nodes),
            "link_count": len(final_links),
            "gateway_count": sum(1 for n in final_nodes if n["role"] == "gateway"),
            "average_confidence": average,
        },
        "nodes": final_nodes,
        "links": final_links,
        "warnings": warnings,
    }


def find_node_by_address(topology: dict[str, Any], address: str) -> dict[str, Any] | None:
    """Return the first node whose addresses include ``address``."""

    for node in topology.get("nodes", []):
        candidates = [a.split("/", 1)[0] for a in node.get("addresses", [])]
        if address in candidates:
            return node
    return None


def validate_topology_schema(topology: dict[str, Any]) -> list[str]:
    """Perform cheap structural checks on a topology document."""

    errors: list[str] = []
    if topology.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {topology.get('schema_version')!r}")
    nodes = topology.get("nodes")
    links = topology.get("links")
    if not isinstance(nodes, list) or not isinstance(links, list):
        errors.append("topology must contain 'nodes' and 'links' arrays")
        return errors
    ids = [node.get("id") for node in nodes]
    if len(ids) != len(set(ids)):
        errors.append("duplicate node ids found")
    known = set(ids)
    for link in links:
        if link.get("source") not in known or link.get("target") not in known:
            errors.append(f"link {link.get('id')} references an unknown node")
        conf = link.get("confidence") or {}
        score = conf.get("score")
        if not isinstance(score, (int, float)) or not 0 <= score <= 1:
            errors.append(f"link {link.get('id')} has an invalid confidence score")
    for node in nodes:
        conf = node.get("confidence") or {}
        score = conf.get("score")
        if not isinstance(score, (int, float)) or not 0 <= score <= 1:
            errors.append(f"node {node.get('id')} has an invalid confidence score")
        if "pt_mapping" not in node:
            errors.append(f"node {node.get('id')} has no pt_mapping")
    return errors


__all__ = [
    "LOCAL_NODE_ID",
    "SCHEMA_VERSION",
    "build_topology",
    "find_node_by_address",
    "node_id_from_ip",
    "node_id_from_mac",
    "validate_topology_schema",
]
