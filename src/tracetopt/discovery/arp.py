"""ARP / neighbour cache discovery (read-only)."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any

from ..models import Neighbor
from .runner import CommandRunner, host_platform


def normalise_mac(value: str | None) -> str | None:
    if not value:
        return None
    parts = re.findall(r"[0-9a-fA-F]{2}", value)
    if len(parts) != 6:
        return None
    return ":".join(p.lower() for p in parts)


def _valid_ipv4(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return str(ipaddress.IPv4Address(value.strip()))
    except ValueError:
        return None


def _parse_neigh_json(stdout: str) -> list[Neighbor]:
    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, list):
        return []
    neighbors: list[Neighbor] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        ip = _valid_ipv4(entry.get("ip"))
        mac = normalise_mac(entry.get("mac"))
        state = entry.get("state")
        if not ip or not mac:
            continue
        if mac == "00:00:00:00:00:00":
            continue
        if isinstance(state, list):
            state = state[0] if state else None
        if isinstance(state, str) and state.lower() in {"failed", "incomplete", "none"}:
            continue
        neighbors.append(Neighbor(ipv4=ip, mac=mac, dev=entry.get("dev"), state=state))
    return neighbors


def _parse_arp_a(stdout: str) -> list[Neighbor]:
    neighbors: list[Neighbor] = []
    dev: str | None = None
    header = re.compile(r"^\s*Interface:\s*([0-9.]+)", re.IGNORECASE)
    row = re.compile(
        r"^\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)\s+([0-9a-fA-F\-]{17})\s+(\w+)"
    )
    for line in stdout.splitlines():
        header_match = header.match(line)
        if header_match:
            dev = header_match.group(1)
            continue
        match = row.match(line)
        if not match:
            continue
        ip = _valid_ipv4(match.group(1))
        mac = normalise_mac(match.group(2))
        if not ip or not mac or mac == "00:00:00:00:00:00":
            continue
        neighbors.append(Neighbor(ipv4=ip, mac=mac, dev=dev, state=match.group(3).lower()))
    return neighbors


def discover_neighbors(runner: CommandRunner, platform_token: str | None = None) -> list[Neighbor]:
    os_name = platform_token or host_platform()
    if os_name == "windows":
        result = runner.run(["arp", "-a"])
        parsed = _parse_arp_a(result.stdout)
    else:
        result = runner.run(["ip", "-j", "-4", "neigh", "show"])
        parsed = _parse_neigh_json(result.stdout)

    # Deduplicate by (ip, mac); the same neighbour may appear on several
    # interfaces in unusual setups.
    seen: set[tuple[str, str]] = set()
    unique: list[Neighbor] = []
    for neighbor in parsed:
        key = (neighbor.ipv4, neighbor.mac)
        if key in seen:
            continue
        seen.add(key)
        unique.append(neighbor)
    return unique


__all__ = ["_parse_arp_a", "_parse_neigh_json", "discover_neighbors", "normalise_mac"]
