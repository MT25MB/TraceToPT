"""IPv4 routing table discovery (read-only)."""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Any

from ..models import Route
from .runner import CommandRunner, host_platform


def _valid_destination(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    if value == "default":
        return "0.0.0.0/0"
    try:
        return str(ipaddress.IPv4Network(value, strict=False))
    except ValueError:
        return None


def _parse_ip_route_json(stdout: str) -> list[Route]:
    try:
        payload = json.loads(stdout)
    except (ValueError, TypeError):
        return []
    if not isinstance(payload, list):
        return []
    routes: list[Route] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        destination = _valid_destination(entry.get("dst"))
        if not destination:
            continue
        gateway = entry.get("gateway")
        if isinstance(gateway, str) and gateway.strip():
            gateway = gateway.strip()
            try:
                ipaddress.IPv4Address(gateway)
            except ValueError:
                gateway = None
            else:
                if gateway == "0.0.0.0":
                    gateway = None
        else:
            gateway = None
        try:
            metric = int(entry.get("metric", 0))
        except (TypeError, ValueError):
            metric = 0
        routes.append(
            Route(
                destination=destination,
                via=gateway,
                dev=entry.get("dev"),
                metric=metric,
                protocol=entry.get("protocol"),
                scope=entry.get("scope"),
            )
        )
    return routes


def _netmask_to_prefix(mask: str) -> int | None:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return None


def _parse_route_print(stdout: str) -> list[Route]:
    """Parse the 'Active Routes' table emitted by ``route print -4``."""

    routes: list[Route] = []
    in_table = False
    row = re.compile(
        r"^\s*(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+"
        r"(\d+\.\d+\.\d+\.\d+|On-link)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s*"
        r"$",
        re.IGNORECASE,
    )
    for line in stdout.splitlines():
        if "Network Destination" in line and "Netmask" in line:
            in_table = True
            continue
        if not in_table:
            continue
        if not line.strip():
            if routes:
                break
            continue
        match = row.match(line)
        if not match:
            continue
        network, mask, gateway, _interface, metric = match.groups()
        prefix = _netmask_to_prefix(mask)
        if prefix is None:
            continue
        destination = str(ipaddress.IPv4Network(f"{network}/{prefix}", strict=False))
        routes.append(
            Route(
                destination=destination,
                via=None if gateway.lower() in {"0.0.0.0", "on-link"} else gateway,
                dev=None,
                metric=int(metric),
                protocol=None,
                scope=None,
            )
        )
    return routes


def _parse_netstat_rn(stdout: str) -> list[Route]:
    """Parse the macOS/BSD ``netstat -rn -f inet`` table."""

    routes: list[Route] = []
    in_table = False
    for line in stdout.splitlines():
        if line.strip() == "Internet:":
            in_table = True
            continue
        if not in_table:
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        destination = _valid_destination(parts[0])
        if not destination:
            continue
        gateway = parts[1]
        via: str | None = None
        try:
            ipaddress.IPv4Address(gateway)
            via = gateway
        except ValueError:
            via = None
        routes.append(
            Route(
                destination=destination,
                via=via,
                dev=parts[3],
                metric=0,
                protocol=None,
                scope=None,
            )
        )
    return routes


def discover_routes(runner: CommandRunner, platform_token: str | None = None) -> list[Route]:
    os_name = platform_token or host_platform()
    if os_name == "windows":
        result = runner.run(["route", "print", "-4"])
        return _parse_route_print(result.stdout)
    if os_name == "darwin":
        result = runner.run(["netstat", "-rn", "-f", "inet"])
        return _parse_netstat_rn(result.stdout)
    result = runner.run(["ip", "-j", "-4", "route", "show"])
    return _parse_ip_route_json(result.stdout)


def default_gateway(routes: list[Route]) -> Route | None:
    """Return the lowest-metric IPv4 default route, if one exists."""

    defaults = [route for route in routes if route.is_default]
    if not defaults:
        return None
    return min(defaults, key=lambda r: (r.metric, r.via or "", r.dev or ""))


__all__ = [
    "_parse_ip_route_json",
    "_parse_netstat_rn",
    "_parse_route_print",
    "default_gateway",
    "discover_routes",
]
