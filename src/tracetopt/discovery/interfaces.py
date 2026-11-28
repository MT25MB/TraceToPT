"""Local IPv4 interface discovery (read-only)."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any, Sequence

from ..models import Interface
from .runner import CommandRunner, host_platform


def _normalise_mac(value: str | None) -> str | None:
    if not value:
        return None
    parts = re.findall(r"[0-9a-fA-F]{2}", value)
    if len(parts) != 6:
        return None
    mac = ":".join(p.lower() for p in parts)
    if mac == "00:00:00:00:00:00":
        return None  # loopback and tunnel interfaces have no real link address
    return mac


def _prefix_to_dotted(prefix: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{prefix}").netmask)


def _parse_ip_addr_json(stdout: str) -> list[Interface]:
    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, list):
        return []
    result: list[Interface] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        addresses: list[str] = []
        for addr in entry.get("addr_info") or []:
            if not isinstance(addr, dict) or addr.get("family") != "inet":
                continue
            ip = addr.get("local")
            prefix = addr.get("prefixlen")
            if isinstance(ip, str) and isinstance(prefix, int):
                addresses.append(f"{ip}/{prefix}")
        try:
            mtu = int(entry["mtu"]) if entry.get("mtu") is not None else None
        except (TypeError, ValueError):
            mtu = None
        result.append(
            Interface(
                name=str(entry.get("ifname", "unknown")),
                addresses=addresses,
                mac=_normalise_mac(entry.get("address")),
                mtu=mtu,
                oper_state=entry.get("operstate"),
            )
        )
    return result


def _parse_ipconfig(stdout: str) -> list[Interface]:
    """Minimal Windows ``ipconfig /all`` parser.

    Windows exposes far less structured data than ``ip -j``; unparsable
    adapters are skipped and reported by the caller as a warning.
    """

    blocks = re.split(r"\n(?=\S)", stdout)
    result: list[Interface] = []
    for block in blocks:
        name_match = re.search(r"^(.+?):\s*$", block, flags=re.MULTILINE)
        if not name_match:
            continue
        name = name_match.group(1).strip()
        if "adapter" not in name.lower():
            continue
        ipv4_match = re.search(r"IPv4 (?:Address|IP Address)[^:]*:\s*([0-9.]+)", block)
        if not ipv4_match:
            continue
        mask_match = re.search(r"Subnet Mask[^:]*:\s*([0-9.]+)", block)
        mac_match = re.search(r"Physical Address[^:]*:\s*([\-0-9A-Fa-f]{17})", block)
        prefix = 24
        if mask_match:
            try:
                prefix = ipaddress.IPv4Network(f"0.0.0.0/{mask_match.group(1)}").prefixlen
            except ValueError:
                prefix = 24
        result.append(
            Interface(
                name=name,
                addresses=[f"{ipv4_match.group(1)}/{prefix}"],
                mac=_normalise_mac(mac_match.group(1)) if mac_match else None,
                mtu=None,
                oper_state=None,
            )
        )
    return result


def discover_interfaces(
    runner: CommandRunner,
    platform_token: str | None = None,
) -> list[Interface]:
    """Return local interfaces with IPv4 addresses and link-layer addresses."""

    os_name = platform_token or host_platform()
    if os_name == "windows":
        result = runner.run(["ipconfig", "/all"])
        interfaces = _parse_ipconfig(result.stdout)
        command = "ipconfig /all"
    else:
        result = runner.run(["ip", "-j", "-4", "addr", "show"])
        interfaces = _parse_ip_addr_json(result.stdout)
        command = "ip -j -4 addr show"

    if not result.ok and not interfaces:
        # Keep the project honest: an empty result is not silently turned into
        # a fabricated topology.  The caller records the command in warnings.
        return []
    _ = command  # documented in the discovery metadata rather than the model
    return interfaces


def interface_prefix(interface: Interface) -> int | None:
    """Return the first IPv4 prefix length of an interface, if present."""

    for address in interface.addresses:
        if "/" in address:
            try:
                return int(address.rsplit("/", 1)[1])
            except ValueError:
                continue
    return None


def interface_netmask(interface: Interface) -> str | None:
    prefix = interface_prefix(interface)
    return _prefix_to_dotted(prefix) if prefix is not None else None


__all__ = [
    "discover_interfaces",
    "interface_netmask",
    "interface_prefix",
    "_parse_ip_addr_json",
    "_parse_ipconfig",
]
