"""Normalized topology and validation JSON adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..io_utils import write_json
from .base import (
    BaseExporter,
    ExportError,
    ExportResult,
    require_exportable_topology,
)


class JsonBundleExporter(BaseExporter):
    name = "json-bundle"
    description = "Normalized topology.json and validation.json"
    output_extensions = (".json",)
    output_patterns = ("topology.json", "validation.json")

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        require_exportable_topology(topology, self.name)
        validation = topology.get("_validation")
        if not isinstance(validation, dict):
            raise ExportError(
                "exporter 'json-bundle' requires validation data under '_validation'",
                exporter=self.name,
            )
        result = ExportResult(exporter=self.name)
        normalized = {
            key: value
            for key, value in topology.items()
            if not (isinstance(key, str) and key.startswith("_"))
        }
        result.add(write_json(out_dir / "topology.json", normalized))
        result.add(write_json(out_dir / "validation.json", validation))
        return result


__all__ = ["JsonBundleExporter"]
