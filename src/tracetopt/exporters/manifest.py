"""Packet Tracer planning manifest adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..io_utils import write_json, write_text
from ..packet_tracer import build_wiring_manifest, render_script_commands
from .base import BaseExporter, ExportResult, require_exportable_topology


class ManifestExporter(BaseExporter):
    name = "manifest"
    description = "Packet Tracer wiring manifest and annotated setup commands"
    output_extensions = (".json", ".txt")
    output_patterns = ("pt_wiring_manifest.json", "pt_script_commands.txt")

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        require_exportable_topology(topology, self.name)
        result = ExportResult(exporter=self.name)
        manifest = build_wiring_manifest(
            topology, coordinates=topology.get("_coordinates")
        )
        result.add(write_json(out_dir / "pt_wiring_manifest.json", manifest))
        result.add(
            write_text(
                out_dir / "pt_script_commands.txt", render_script_commands(topology, manifest)
            )
        )
        return result


__all__ = ["ManifestExporter"]
