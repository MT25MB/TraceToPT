"""Orchestration of the passive/bounded discovery stage."""

from __future__ import annotations

import platform
import socket
import sys
from collections.abc import Iterable

from ..models import HostInfo, Observations
from .arp import discover_neighbors
from .interfaces import discover_interfaces
from .oui import BUNDLED_OUI, OuiEntry, load_oui_file, lookup_oui
from .routes import default_gateway, discover_routes
from .runner import CommandRunner, default_runner, host_platform
from .traceroute import MAX_HOPS, discover_traces


def discover(
    runner: CommandRunner | None = None,
    targets: Iterable[str] = (),
    max_hops: int = MAX_HOPS,
    platform_token: str | None = None,
    hostname: str | None = None,
    skip_traces: bool = False,
) -> Observations:
    """Collect interfaces, routes, neighbours and bounded traces.

    No command in this stage changes host state.  Failures are recorded as
    warnings instead of being hidden, so downstream confidence scores can
    reflect missing evidence.
    """

    runner = runner or default_runner()
    os_name = platform_token or host_platform()
    warnings: list[str] = []

    interfaces = discover_interfaces(runner, os_name)
    if not interfaces:
        warnings.append("No local IPv4 interfaces were discovered; check iproute2/ipconfig availability.")

    routes = discover_routes(runner, os_name)
    if not routes:
        warnings.append("No IPv4 routes were discovered; gateway inference is unavailable.")

    neighbors = discover_neighbors(runner, os_name)
    if not neighbors:
        warnings.append("No ARP/neighbour entries were discovered (only same-subnet L2 neighbours are visible).")

    gateway = default_gateway(routes)
    trace_targets: list[str] = []
    if not skip_traces:
        if gateway and gateway.via:
            trace_targets.append(gateway.via)
        trace_targets.extend(target for target in targets if target)

    traces = discover_traces(runner, trace_targets, max_hops=max_hops, platform_token=os_name)
    if skip_traces:
        warnings.append("Traceroute skipped (--skip-trace); hops and their evidence are absent.")
    for trace in traces:
        if trace.error:
            warnings.append(f"Traceroute to {trace.target} failed: {trace.error}")

    host = HostInfo(
        hostname=hostname or socket.gethostname(),
        platform=os_name,
        python_version=platform.python_version(),
    )
    if hostname is None and (not host.hostname or sys.platform == "win32" and not host.hostname):
        host = HostInfo(hostname="unknown-host", platform=os_name, python_version=platform.python_version())

    return Observations(
        host=host,
        interfaces=interfaces,
        routes=routes,
        neighbors=neighbors,
        traces=traces,
        warnings=warnings,
    )


__all__ = [
    "BUNDLED_OUI",
    "MAX_HOPS",
    "OuiEntry",
    "default_runner",
    "discover",
    "host_platform",
    "load_oui_file",
    "lookup_oui",
]
