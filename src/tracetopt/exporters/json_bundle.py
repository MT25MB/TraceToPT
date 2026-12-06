"""Normalized topology and validation JSON adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..io_utils import write_json
from .base import BaseExporter, ExportResult, require_exportable_topology


class JsonBundleExporter(BaseExporter):
    name = "json-bundle"
    description = "Normalized topology.json and validation.json"
    output_extensions = (".json",)
    output_patterns = ("topology.json", "validation.json")

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        require_exportable_topology(topology, self.name)
        result = ExportResult(exporter=self.name)
        normalized = {
            key: value
            for key, value in topology.items()
            if not (isinstance(key, str) and key.startswith("_"))
        }
        # topology.json is always written: it is the document the viewer loads.
        result.add(write_json(out_dir / "topology.json", normalized))
        validation = topology.get("_validation")
        if isinstance(validation, dict):
            result.add(write_json(out_dir / "validation.json", validation))
        else:
            result.reason = (
                "validation.json skipped: no validation data supplied "
                "(run validate or pass --validation)"
            )
        return result


__all__ = ["JsonBundleExporter"]
