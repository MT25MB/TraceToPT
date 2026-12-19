"""Validate a topology against reachability and internal consistency.

Validation is evidence-preserving: it reports discrepancies with the
confidence of the affected node rather than silently "fixing" the graph.
"""

from __future__ import annotations

import ipaddress
from dataclasses import asdict, dataclass, field
from typing import Any

from .discovery.runner import CommandRunner, default_runner, host_platform
from .topology import LOCAL_NODE_ID, validate_topology_schema


@dataclass
class Check:
    name: str
    status: str  # pass | warn | fail | skip
    detail: str


@dataclass
class ValidationReport:
    checks: list[Check] = field(default_factory=list)
    discrepancies: list[dict[str, Any]] = field(default_factory=list)
    reachability: dict[str, dict[str, Any]] = field(default_factory=dict)

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append(Check(name=name, status=status, detail=detail))

    def discrepancy(
        self,
        kind: str,
        detail: str,
        confidence: str = "unknown",
        node: str | None = None,
    ) -> None:
        self.discrepancies.append(
            {"kind": kind, "detail": detail, "confidence": confidence, "node": node}
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "checks": [asdict(c) for c in self.checks],
            "discrepancies": self.discrepancies,
            "reachability": self.reachability,
            "summary": {
                "checks": len(self.checks),
                "discrepancies": len(self.discrepancies),
                "reachable": sum(
                    1 for r in self.reachability.values() if r.get("reachable") is True
                ),
                "unreachable": sum(
                    1 for r in self.reachability.values() if r.get("reachable") is False
                ),
            },
        }


def _addresses(topology: dict[str, Any]) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for node in topology.get("nodes", []):
        for address in node.get("addresses") or []:
            mapping[address.split("/", 1)[0]] = node
    return mapping


def _linked(topology: dict[str, Any], a: str, b: str) -> bool:
    for link in topology.get("links", []):
        endpoints = {link.get("source"), link.get("target")}
        if endpoints == {a, b}:
            return True
    return False


def _ping_command(os_name: str, address: str) -> list[str]:
    if os_name == "windows":
        return ["ping", "-n", "1", "-w", "1000", address]
    if os_name == "darwin":
        # BSD ping -W is a timeout in milliseconds, unlike Linux where it is seconds.
        return ["ping", "-c", "1", "-W", "1000", address]
    return ["ping", "-c", "1", "-W", "1", address]


def ping_address(
    runner: CommandRunner,
    address: str,
    platform_token: str | None = None,
) -> dict[str, Any]:
    """Perform one bounded ICMP probe and normalise the result."""

    os_name = platform_token or host_platform()
    try:
        address = str(ipaddress.IPv4Address(address))
    except ValueError:
        # Never pass arbitrary text (for example "--help") to ping as an option.
        return {
            "address": address,
            "command": "",
            "reachable": False,
            "returncode": None,
            "output_excerpt": "not an IPv4 address; probe skipped",
        }
    argv = _ping_command(os_name, address)
    result = runner.run(argv)
    excerpt = (result.stdout or result.stderr or "").strip().splitlines()
    snippet = excerpt[0][:200] if excerpt else ""
    reachable = result.returncode == 0
    return {
        "address": address,
        "command": " ".join(argv),
        "reachable": reachable,
        "returncode": result.returncode,
        "output_excerpt": snippet,
    }


def validate_topology(
    topology: dict[str, Any],
    runner: CommandRunner | None = None,
    perform_reachability: bool = True,
    platform_token: str | None = None,
) -> ValidationReport:
    """Run structural, route/graph and reachability checks."""

    report = ValidationReport()
    os_name = platform_token or host_platform()

    schema_errors = validate_topology_schema(topology)
    report.add(
        "schema",
        "fail" if schema_errors else "pass",
        "; ".join(schema_errors) if schema_errors else "topology structure is valid",
    )
    for error in schema_errors:
        report.discrepancy("schema", error)

    nodes = topology.get("nodes", [])
    links = topology.get("links", [])
    by_id = {node.get("id"): node for node in nodes}
    by_address = _addresses(topology)
    local_interfaces = {
        str(iface.get("name")) for iface in topology.get("source", {}).get("interfaces", [])
    }

    dangling = [
        link.get("id")
        for link in links
        if link.get("source") not in by_id or link.get("target") not in by_id
    ]
    report.add(
        "graph_links",
        "fail" if dangling else "pass",
        f"{len(links)} link(s) checked; {len(dangling)} dangling endpoint(s)",
    )

    self_loops = [
        link.get("id") for link in links if link.get("source") == link.get("target")
    ]
    report.add(
        "graph_self_loops",
        "fail" if self_loops else "pass",
        f"{len(self_loops)} self-loop(s)",
    )

    # Route/graph consistency.
    routes = topology.get("source", {}).get("routes", [])
    missing_next_hops: list[str] = []
    missing_devices: list[str] = []
    default_via: str | None = None
    for route in routes:
        via = route.get("via")
        if via and via not in by_address:
            missing_next_hops.append(f"{route.get('destination')} via {via}")
        dev = route.get("dev")
        if dev and dev not in local_interfaces:
            missing_devices.append(f"{route.get('destination')} on {dev}")
        if route.get("destination") in {"0.0.0.0/0", "default"} and via:
            default_via = via
    report.add(
        "route_next_hops",
        "warn" if missing_next_hops else "pass",
        f"{len(missing_next_hops)} route next hop(s) absent from the graph",
    )
    for item in missing_next_hops:
        report.discrepancy("route_next_hop_missing", f"Route next hop not in topology: {item}")
    report.add(
        "route_devices",
        "warn" if missing_devices else "pass",
        f"{len(missing_devices)} route device(s) absent from observed interfaces",
    )
    for item in missing_devices:
        report.discrepancy("route_device_missing", f"Route egress device not observed: {item}")

    gateway_nodes = [n for n in nodes if n.get("role") == "gateway"]
    if default_via:
        gateway_ok = default_via in by_address
        report.add(
            "default_gateway",
            "pass" if gateway_ok else "warn",
            f"default route via {default_via}; "
            f"{'gateway node present' if gateway_ok else 'gateway node missing'}",
        )
        if not gateway_ok:
            report.discrepancy(
                "gateway_missing",
                f"Default route via {default_via} has no corresponding node",
            )
    else:
        report.add(
            "default_gateway",
            "warn",
            "no default route with a next hop was observed",
        )

    if len(gateway_nodes) > 1:
        report.discrepancy(
            "multiple_gateways",
            f"{len(gateway_nodes)} gateway nodes were inferred; verify the active path",
        )

    # Traceroute continuity and coverage.
    trace_gaps: list[str] = []
    for trace in topology.get("source", {}).get("traces", []):
        for raw in topology.get("source", {}).get("trace_hops", []):
            if raw.get("target") != trace.get("target"):
                continue
            for hop in raw.get("hops", []):
                address = hop.get("address")
                if address and address not in by_address:
                    trace_gaps.append(f"{trace.get('target')} ttl {hop.get('ttl')}: {address}")
    report.add(
        "traceroute_continuity",
        "warn" if trace_gaps else "pass",
        f"{len(trace_gaps)} traceroute hop(s) not represented as nodes",
    )
    for item in trace_gaps:
        report.discrepancy("traceroute_hop_missing", f"Hop not in topology: {item}", "low")

    # Reachability (opt-out for offline validation).
    if not perform_reachability:
        report.add("reachability", "skip", "live reachability checks disabled (offline mode)")
    else:
        runner = runner or default_runner()
        targets: list[str] = []
        for address, node in by_address.items():
            if node.get("id") == LOCAL_NODE_ID or address in targets:
                continue
            targets.append(address)
        unreachable: list[str] = []
        for address in sorted(targets):
            outcome = ping_address(runner, address, os_name)
            report.reachability[address] = outcome
            if not outcome["reachable"]:
                node = by_address[address]
                unreachable.append(address)
                report.discrepancy(
                    "reachability_failed",
                    f"{address} did not answer a bounded ICMP probe "
                    f"({outcome['output_excerpt'] or 'no output'})",
                    str((node.get("confidence") or {}).get("level", "unknown")),
                    str(node.get("id")),
                )
        report.add(
            "reachability",
            "warn" if unreachable else "pass",
            f"{len(targets)} address(es) probed; {len(unreachable)} unreachable",
        )

    return report


__all__ = ["Check", "ValidationReport", "ping_address", "validate_topology"]
