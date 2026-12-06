"""Example custom TopologyExporter adapter.

Run this file directly to register the adapter in the current process, or copy
the class into your own package. It writes a Markdown summary without touching
discovery, validation, or IOS generation.

    python -m pip install -e .
    python examples/custom_exporter.py

To use it from the CLI in the same process:

    from tracetopt.cli import main
    from tracetopt.exporters import register

    register(MarkdownSummaryExporter)
    main(["export", "--topology", "topology.json", "--exporters", "markdown-summary"])

A separate installation can also provide an entry point in the
``tracetopt.exporters`` group; the registry loads those at import time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tracetopt.exporters import register
from tracetopt.exporters.base import (
    BaseExporter,
    ExportResult,
    require_exportable_topology,
)
from tracetopt.io_utils import write_text


class MarkdownSummaryExporter(BaseExporter):
    name = "markdown-summary"
    description = "Compact Markdown summary of nodes, links, and confidence"
    output_extensions = (".md",)
    output_patterns = ("topology_summary.md",)

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        require_exportable_topology(topology, self.name)
        nodes = topology.get("nodes") or []
        links = topology.get("links") or []
        lines = [
            "# Topology summary",
            "",
            f"Nodes: {len(nodes)}. Links: {len(links)}.",
            "",
            "## Nodes",
            "",
        ]
        for node in nodes:
            confidence = node.get("confidence") or {}
            lines.append(
                f"- {node.get('label', node.get('id'))}: "
                f"{confidence.get('level', 'unknown')} "
                f"({confidence.get('score', 0)})"
            )
        lines.extend(["", "## Links", ""])
        for link in links:
            lines.append(
                f"- {link.get('source')} to {link.get('target')}: "
                f"{link.get('type', 'unknown')}"
            )
        lines.append("")
        result = ExportResult(exporter=self.name)
        result.add(write_text(out_dir / "topology_summary.md", "\n".join(lines)))
        return result


if __name__ == "__main__":
    register(MarkdownSummaryExporter)
    print(f"Registered '{MarkdownSummaryExporter.name}'. Import this class in your CLI process.")
