"""Human-readable Markdown report generation."""

from __future__ import annotations

from typing import Any


def _confidence_cell(conf: dict[str, Any]) -> str:
    score = conf.get("score", 0)
    level = conf.get("level", "unknown")
    return f"{level} ({score:.2f})"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |")
    return "\n".join(lines)


def render_report(
    topology: dict[str, Any],
    validation: dict[str, Any] | None = None,
) -> str:
    """Render a Markdown report for a topology document."""

    out: list[str] = []
    out.append("# TraceToPT discovery report")
    out.append("")
    out.append(
        f"Generated: `{topology.get('generated_at', 'unknown')}`  \n"
        f"Schema: `{topology.get('schema_version', 'unknown')}`"
    )
    out.append("")
    summary = topology.get("summary", {})
    out.append("## Summary")
    out.append("")
    out.append(
        f"- Nodes: **{summary.get('node_count', 0)}**  \n"
        f"- Links: **{summary.get('link_count', 0)}**  \n"
        f"- Inferred gateways: **{summary.get('gateway_count', 0)}**  \n"
        f"- Average node confidence: **{summary.get('average_confidence', 0)}**"
    )
    out.append("")
    host = topology.get("source", {}).get("host", {})
    out.append(
        f"Observing host: `{host.get('hostname', 'unknown')}` on "
        f"`{host.get('platform', 'unknown')}` (Python {host.get('python_version', '?')})."
    )
    out.append("")
    out.append("## Method and limits")
    out.append("")
    out.append(
        "TraceToPT read local IPv4 interfaces, the routing table, the ARP/neighbour "
        "cache and a bounded traceroute. It did **not** sniff promiscuous traffic, "
        "query SNMP, or read CDP/LLDP. ARP reveals only same-subnet layer-2 "
        "neighbours; traceroute IPs may represent load balancers, tunnels or "
        "filtered paths; NAT and firewalls can hide or falsify hops. MAC OUI "
        "lookups identify a vendor allocation, not a device model or role."
    )
    out.append("")
    out.append("## Nodes")
    out.append("")
    rows: list[list[str]] = []
    for node in topology.get("nodes", []):
        conf = node.get("confidence") or {}
        pt = node.get("pt_mapping") or {}
        rows.append(
            [
                str(node.get("label", "")),
                str(node.get("role", "")),
                ", ".join(node.get("addresses") or []) or "-",
                str(node.get("mac") or "-"),
                str((node.get("vendor_hint") or {}).get("vendor") or "-"),
                str(pt.get("pt_model", "-")),
                _confidence_cell(conf),
            ]
        )
    out.append(
        _table(
            ["Node", "Role", "Addresses", "MAC", "OUI vendor", "PT model", "Confidence"],
            rows,
        )
    )
    out.append("")
    out.append("## Links")
    out.append("")
    link_rows = [
        [
            str(link.get("id", "")),
            str(link.get("source", "")),
            str(link.get("target", "")),
            str(link.get("type", "")),
            ", ".join(link.get("evidence") or []),
            _confidence_cell(link.get("confidence") or {}),
        ]
        for link in topology.get("links", [])
    ]
    out.append(_table(["Link", "From", "To", "Type", "Evidence", "Confidence"], link_rows))
    out.append("")

    routes = topology.get("source", {}).get("routes", [])
    if routes:
        out.append("## Observed routes")
        out.append("")
        out.append(
            _table(
                ["Destination", "Via", "Device", "Metric"],
                [
                    [
                        str(r.get("destination", "")),
                        str(r.get("via") or "-"),
                        str(r.get("dev") or "-"),
                        str(r.get("metric", 0)),
                    ]
                    for r in routes
                ],
            )
        )
        out.append("")

    out.append("## Confidence interpretation")
    out.append("")
    out.append(
        "- **high (>= 0.85)**: directly observed or strongly corroborated.\n"
        "- **medium (0.60-0.84)**: observed by one reliable method or weakly corroborated.\n"
        "- **low (< 0.60)**: inferred; verify before relying on it."
    )
    out.append("")

    warnings = topology.get("warnings") or []
    out.append("## Warnings and limitations")
    out.append("")
    if warnings:
        out.extend(f"- {warning}" for warning in warnings)
    else:
        out.append("- None recorded during this run.")
    out.append("")
    out.append(
        "- Cisco Packet Tracer is a simulator. Generated IOS snippets must be reviewed "
        "and pasted manually; the wiring manifest is a planning artifact, not an "
        "importable Packet Tracer file. Simulated IOS behaviour does not reproduce "
        "real hardware exactly."
    )
    out.append("")

    if validation is not None:
        out.append("## Validation")
        out.append("")
        checks = validation.get("checks", [])
        out.append(
            _table(
                ["Check", "Status", "Detail"],
                [
                    [str(c.get("name", "")), str(c.get("status", "")), str(c.get("detail", ""))]
                    for c in checks
                ],
            )
        )
        out.append("")
        discrepancies = validation.get("discrepancies", [])
        out.append(f"Discrepancies: **{len(discrepancies)}**")
        out.append("")
        for item in discrepancies:
            out.append(
                f"- `{item.get('kind', 'unknown')}`: {item.get('detail', '')} "
                f"(confidence {item.get('confidence', 'unknown')})"
            )
        out.append("")

    out.append("## Suggested next steps")
    out.append("")
    out.append(
        "1. Open `topology_viewer.html` and load `topology.json`.\n"
        "2. Compare inferred links with physical cabling and LLDP/CDP output.\n"
        "3. Review the IOS snippets before pasting them into Packet Tracer.\n"
        "4. Adjust device models and port names in Packet Tracer to match your lab."
    )
    out.append("")
    return "\n".join(out)


__all__ = ["render_report"]
