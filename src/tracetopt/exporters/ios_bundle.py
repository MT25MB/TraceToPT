"""Starter IOS bundle adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..io_utils import write_text
from ..ios import generate_ios_configs, join_ios_configs
from ..report import render_report
from .base import BaseExporter, ExportResult, require_exportable_topology


class IosBundleExporter(BaseExporter):
    name = "ios-bundle"
    description = "Topology report and starter IOS files per node"
    output_extensions = (".md", ".ios", ".txt")
    output_patterns = ("topology_report.md", "ios_configs/*.ios", "ios_configs/ios_bundle.txt")

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        require_exportable_topology(topology, self.name)
        result = ExportResult(exporter=self.name)
        result.add(
            write_text(
                out_dir / "topology_report.md",
                render_report(topology, topology.get("_validation")),
            )
        )
        configs = generate_ios_configs(topology)
        ios_dir = out_dir / "ios_configs"
        ios_dir.mkdir(parents=True, exist_ok=True)
        for node_id, config_text in configs.items():
            result.add(write_text(ios_dir / f"{node_id}.ios", config_text))
        result.add(
            write_text(ios_dir / "ios_bundle.txt", join_ios_configs(topology, configs))
        )
        return result


__all__ = ["IosBundleExporter"]
