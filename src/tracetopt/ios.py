"""Starter Cisco IOS configuration generation.

Generated snippets are *examples*.  They are intentionally annotated with
warnings because passive discovery cannot know interface numbering, VTP/VLAN
design, authentication, or the operator's addressing plan.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

from .discovery.routes import default_gateway
from .models import Route
from .topology import LOCAL_NODE_ID, find_node_by_address

_HEADER = (
    "! ==============================================================\n"
    "! TraceToPT starter configuration — REVIEW BEFORE APPLYING\n"
    "! Derived from passive discovery; interface numbers and masks are\n"
    "! assumptions, not verified device facts.\n"
    "! ==============================================================\n"
)


def _safe_hostname(node: dict[str, Any]) -> str:
    role = re.sub(r"[^A-Za-z0-9]", "", str(node.get("role", "node")))[:8].upper() or "NODE"
    address = "".join(re.findall(r"\d+", str((node.get("addresses") or [""])[0])))[:8] or "X"
    return f"TT-{role}-{address}"[:30]


def _primary_address(node: dict[str, Any]) -> str | None:
    """Prefer a non-loopback IPv4 address when a node has several."""

    for address in node.get("addresses") or []:
        bare = address.split("/", 1)[0]
        if bare.startswith("127.") or ":" in bare:
            continue
        return address
    return None


def _mask_for(address: str | None) -> tuple[str, bool]:
    """Return (dotted mask, assumed) for an address string."""

    if address and "/" in address:
        ip, _, prefix = address.partition("/")
        try:
            return str(ipaddress.IPv4Network(f"{ip}/{prefix}", strict=False).netmask), False
        except ValueError:
            pass
    return "255.255.255.0", True


def _neighbor_labels(topology: dict[str, Any], node_id: str) -> list[str]:
    labels: list[str] = []
    for link in topology.get("links", []):
        if link.get("source") == node_id:
            other = link.get("target")
        elif link.get("target") == node_id:
            other = link.get("source")
        else:
            continue
        for node in topology.get("nodes", []):
            if node.get("id") == other:
                labels.append(str(node.get("label", other)))
                break
    return sorted(set(labels))


def _routes_for_node(topology: dict[str, Any], address: str) -> list[Route]:
    routes: list[Route] = []
    for raw in topology.get("source", {}).get("routes", []):
        if raw.get("via") == address:
            routes.append(
                Route(
                    destination=str(raw.get("destination", "0.0.0.0/0")),
                    via=raw.get("via"),
                    dev=raw.get("dev"),
                    metric=int(raw.get("metric") or 0),
                    protocol=raw.get("protocol"),
                    scope=raw.get("scope"),
                )
            )
    return routes


def config_for_node(topology: dict[str, Any], node: dict[str, Any]) -> str:
    """Return one annotated IOS snippet for a node."""

    node_id = node.get("id", "unknown")
    role = node.get("role", "unknown")
    device_type = (node.get("pt_mapping") or {}).get("device_type", "unknown")
    conf = node.get("confidence") or {}
    interface = (node.get("pt_mapping") or {}).get("interface_hint", "FastEthernet0")
    neighbors = _neighbor_labels(topology, node_id)
    lines: list[str] = [_HEADER.rstrip("\n")]
    lines.append(f"! Node: {node.get('label')}  (id: {node_id})")
    lines.append(f"! Role: {role} | simulated device type: {device_type}")
    lines.append(
        f"! Discovery confidence: {conf.get('level', 'unknown')} ({conf.get('score', 0)})"
    )
    if node.get("vendor_hint", {}).get("vendor"):
        lines.append(f"! OUI hint: {node['vendor_hint']['vendor']} (indicative only)")
    lines.append("!")
    lines.append("enable")
    lines.append("configure terminal")
    lines.append("!")
    lines.append(f"hostname {_safe_hostname(node)}")
    lines.append("!")

    address = _primary_address(node)
    bare_address = address.split("/", 1)[0] if address else None
    mask, assumed = _mask_for(address)

    if device_type == "router":
        lines.append(f"interface {interface}")
        description = "VERIFY: observed link" + (f" toward {', '.join(neighbors)}" if neighbors else "")
        lines.append(f" description {description}")
        if bare_address:
            lines.append(f" ip address {bare_address} {mask}")
            if assumed:
                lines.append(" ! ASSUMPTION: no prefix was observed; /24 was assumed")
        else:
            lines.append(" ip address dhcp")
            lines.append(" ! ASSUMPTION: no address observed; DHCP fallback used")
        lines.append(" no shutdown")
        lines.append("!")
        for route in _routes_for_node(topology, bare_address or ""):
            destination, _, prefix = route.destination.partition("/")
            if not prefix:
                continue
            route_mask, _ = _mask_for(f"0.0.0.0/{prefix}")
            lines.append(f"ip route {destination} {route_mask} {route.via}  ! observed route")
    elif device_type == "switch":
        lines.append(f"interface {interface}")
        description = "VERIFY: observed L2 neighbour" + (f" toward {', '.join(neighbors)}" if neighbors else "")
        lines.append(f" description {description}")
        lines.append(" switchport mode access")
        lines.append(" spanning-tree portfast")
        lines.append(" no shutdown")
        lines.append("!")
        lines.append("! NOTE: no VLAN plan was discovered; VLAN 1 is left untouched")
    elif device_type in {"pc", "server"}:
        lines.append(f"interface {interface}")
        lines.append(f" description VERIFY: host NIC{(' toward ' + ', '.join(neighbors)) if neighbors else ''}")
        if bare_address:
            lines.append(f" ip address {bare_address} {mask}")
            if assumed:
                lines.append(" ! ASSUMPTION: /24 assumed from incomplete evidence")
        else:
            lines.append(" ip address dhcp")
        lines.append(" no shutdown")
        lines.append("!")
        if node_id == LOCAL_NODE_ID:
            gateway = default_gateway(
                [
                    Route(
                        destination=str(r.get("destination", "0.0.0.0/0")),
                        via=r.get("via"),
                        dev=r.get("dev"),
                    )
                    for r in topology.get("source", {}).get("routes", [])
                ]
            )
            if gateway and gateway.via:
                lines.append(f"ip route 0.0.0.0 0.0.0.0 {gateway.via}  ! observed default route")
                lines.append("!")
    else:
        lines.append("! No device class inferred; no interface configuration generated.")
        lines.append("! Add the correct module manually in Packet Tracer.")

    lines.append("end")
    lines.append("write memory")
    lines.append("! End of generated snippet — verify against the real device before use.")
    return "\n".join(lines) + "\n"


def generate_ios_configs(topology: dict[str, Any]) -> dict[str, str]:
    """Generate a snippet for every node, keyed by node id."""

    return {node["id"]: config_for_node(topology, node) for node in topology.get("nodes", [])}


def join_ios_configs(topology: dict[str, Any], configs: dict[str, str] | None = None) -> str:
    """Concatenate all snippets into one annotated file."""

    configs = configs if configs is not None else generate_ios_configs(topology)
    parts: list[str] = []
    for node in topology.get("nodes", []):
        parts.append(configs.get(node["id"], ""))
    return "\n".join(parts)


def ios_config_for_address(topology: dict[str, Any], address: str) -> str | None:
    node = find_node_by_address(topology, address)
    return config_for_node(topology, node) if node else None


__all__ = [
    "config_for_node",
    "generate_ios_configs",
    "ios_config_for_address",
    "join_ios_configs",
]
