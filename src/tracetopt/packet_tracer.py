"""Cisco Packet Tracer planning exports.

The manifest and script are *planning artifacts*.  Packet Tracer does not offer
a supported API for importing a live-discovered topology, so these files are
meant to be read alongside the GUI: place the listed devices, draw the listed
cables, then paste the annotated commands into each device's CLI.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .ios import config_for_node

SCHEMA_VERSION = "1.0"
IMPORT_NOTE = (
    "Planning artifact only: Packet Tracer has no supported import format for "
    "this manifest. Recreate devices and cables manually in the GUI."
)


def _port_name(base: str, index: int) -> str:
    """Derive a distinct port name from an interface hint."""

    if index == 0:
        return base
    match = re.search(r"(\d+)$", base)
    if match:
        prefix = base[: match.start()]
        return f"{prefix}{int(match.group(1)) + index}"
    return f"{base}/{index + 1}"


def build_wiring_manifest(
    topology: dict[str, Any],
    coordinates: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    """Build ``pt_wiring_manifest.json`` content from a topology."""

    coords = coordinates or {}
    by_id = {node.get("id"): node for node in topology.get("nodes", [])}
    port_counters: dict[str, int] = {node_id: 0 for node_id in by_id}
    ports_by_id: dict[str, list[dict[str, str]]] = {node_id: [] for node_id in by_id}

    devices: list[dict[str, Any]] = []
    for node in topology.get("nodes", []):
        pt = node.get("pt_mapping") or {}
        device: dict[str, Any] = {
            "id": node.get("id"),
            "label": node.get("label"),
            "role": node.get("role"),
            "device_type": pt.get("device_type", "unknown"),
            "pt_model": pt.get("pt_model", "PC-PT"),
            "default_interface": pt.get("interface_hint", "FastEthernet0"),
            "confidence": node.get("confidence", {}),
            "ports": [],
        }
        position = coords.get(str(node.get("id")))
        if position:
            device["position"] = {
                "x": float(position.get("x", 0)),
                "y": float(position.get("y", 0)),
                "grid_px": 20,
            }
        devices.append(device)

    cables: list[dict[str, Any]] = []
    for link in topology.get("links", []):
        source = str(link.get("source"))
        target = str(link.get("target"))
        if source not in by_id or target not in by_id:
            continue
        source_pt = by_id[source].get("pt_mapping") or {}
        target_pt = by_id[target].get("pt_mapping") or {}
        source_port = _port_name(
            str(source_pt.get("interface_hint", "FastEthernet0")), port_counters[source]
        )
        target_port = _port_name(
            str(target_pt.get("interface_hint", "FastEthernet0")), port_counters[target]
        )
        port_counters[source] += 1
        port_counters[target] += 1
        ports_by_id[source].append(
            {"name": source_port, "peer": target, "peer_port": target_port}
        )
        ports_by_id[target].append(
            {"name": target_port, "peer": source, "peer_port": source_port}
        )
        cables.append(
            {
                "id": link.get("id"),
                "type": "straight-through" if link.get("type") == "ethernet" else "l3-logical",
                "endpoints": [
                    {"device": source, "port": source_port},
                    {"device": target, "port": target_port},
                ],
                "evidence": list(link.get("evidence", [])),
                "confidence": link.get("confidence", {}),
            }
        )

    for device in devices:
        device["ports"] = sorted(
            ports_by_id.get(device["id"], []), key=lambda p: p["name"]
        )

    warnings = [
        IMPORT_NOTE,
        "Port names are derived from interface hints and must be verified in Packet Tracer.",
        "Packet Tracer models differ from real hardware; module slots and IOS images are simulated.",
    ]
    for device in devices:
        if device["device_type"] in {"pc", "server"} and len(device["ports"]) > 1:
            warnings.append(
                f"{device['label']} has {len(device['ports'])} planned links but a "
                "PC-PT/Server-PT typically exposes one FastEthernet port; add a "
                "switch or a multi-interface router to reproduce this in Packet Tracer."
            )
    warnings.extend(topology.get("warnings", []))

    return {
        "schema_version": SCHEMA_VERSION,
        "source_topology_schema": topology.get("schema_version"),
        "note": IMPORT_NOTE,
        "layout": {"grid_px": 20, "units": "svg pixels", "authoritative": bool(coords)},
        "devices": devices,
        "cables": cables,
        "warnings": warnings,
    }


def _cable_guidance(cable_type: str | None) -> str:
    if cable_type == "Copper Crossover":
        return "Use a crossover cable between like device classes."
    if cable_type == "Serial DCE":
        return "Add a serial module to both routers. Set clock rate 64000 on the DCE end."
    if cable_type == "Fiber":
        return "Use fiber with matching GBIC or SFP modules on both ends."
    if cable_type == "Copper Straight-Through":
        return "Use a straight-through copper cable for this Ethernet link."
    return "Logical L3 path only. No physical cable was observed; do not draw one automatically."


def render_script_commands(
    topology: dict[str, Any],
    manifest: dict[str, Any] | None = None,
) -> str:
    """Build ``pt_script_commands.txt`` content with annotated commands."""

    manifest = manifest or build_wiring_manifest(topology)
    lines: list[str] = [
        "==============================================================",
        "TraceToPT: annotated Packet Tracer setup commands",
        "==============================================================",
        "NOTICE: Packet Tracer cannot import this file automatically.",
        "Create the devices listed below, draw the cables, then paste each",
        "device's commands into its CLI (CLI tab -> enable -> configure terminal).",
        "All addresses, port numbers and device models are hypotheses derived",
        "from passive discovery. Verify them before applying.",
        "",
        "STEP 1: DEVICES AND PLACEMENT",
        "--------------------------------------------------------------",
    ]

    for device in manifest.get("devices", []):
        position = device.get("position")
        location = (
            f" at ({position['x']:.0f}, {position['y']:.0f})"
            if position
            else " at an arbitrary position"
        )
        lines.append(
            f"# Device: {device.get('label')} | model: {device.get('pt_model')}"
            f" | role: {device.get('role')} | confidence:"
            f" {(device.get('confidence') or {}).get('score', '?')}{location}"
        )
        lines.append(f"#   Drag a '{device.get('pt_model')}' onto the workspace from the device shelf.")
        if device.get("ports"):
            port_summary = ", ".join(
                f"{p['name']} -> {p['peer']}:{p['peer_port']}" for p in device["ports"]
            )
            lines.append(f"#   Planned ports: {port_summary}")

    lines.extend(
        [
            "",
            "STEP 2: CABLES (draw manually with the appropriate cable tool)",
            "--------------------------------------------------------------",
        ]
    )
    for cable in manifest.get("cables", []):
        endpoints = cable.get("endpoints", [])
        if len(endpoints) != 2:
            continue
        a, b = endpoints
        lines.append(
            f"# CABLE {cable.get('id')}: {a.get('device')}:{a.get('port')}"
            f"  <-->  {b.get('device')}:{b.get('port')}"
        )
        lines.append(
            f"#   type: {cable.get('type')} | evidence: {', '.join(cable.get('evidence') or []) or 'none'}"
            f" | confidence: {(cable.get('confidence') or {}).get('score', '?')}"
        )
        lines.append(f"#   {_cable_guidance(cable.get('type'))}")

    lines.extend(
        [
            "",
            "STEP 3: DEVICE COMMANDS (paste into each device CLI)",
            "--------------------------------------------------------------",
        ]
    )
    for node in topology.get("nodes", []):
        conf = node.get("confidence") or {}
        lines.append(
            f"### {node.get('label')} ({(node.get('pt_mapping') or {}).get('pt_model', '?')})"
            f", confidence {conf.get('level', 'unknown')} ({conf.get('score', 0)})"
        )
        snippet = config_for_node(topology, node).rstrip("\n")
        lines.extend(snippet.splitlines())
        lines.append("")

    lines.extend(
        [
            "==============================================================",
            "SIMULATION LIMITS",
            "==============================================================",
            "- Packet Tracer does not reproduce real router CPU, ARP timing or ICMP behaviour exactly.",
            "- Some IOS commands are not implemented in every Packet Tracer version; check the CLI.",
            "- This topology is a hypothesis: NAT, VPNs, load balancing and filtering can hide real paths.",
            "- Generated configs are starters, not production or lab-validated configurations.",
            "",
        ]
    )
    return "\n".join(lines)


__all__ = ["IMPORT_NOTE", "build_wiring_manifest", "render_script_commands"]
