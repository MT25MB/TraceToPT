"""Interface and result types for topology exporters.

Exporters receive a topology document and an output directory. They never call
discovery, validation, or IOS generation directly; core modules supply those
values and the adapters only write files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class ExportError(RuntimeError):
    """An exporter cannot produce output because an input is missing or invalid."""

    def __init__(
        self,
        message: str,
        *,
        exporter: str = "",
        missing_dependency: str | None = None,
    ) -> None:
        super().__init__(message)
        self.exporter = exporter
        self.missing_dependency = missing_dependency

    def to_dict(self) -> dict[str, Any]:
        return {
            "exporter": self.exporter,
            "message": str(self),
            "missing_dependency": self.missing_dependency,
        }


@dataclass
class ExportResult:
    """What one exporter wrote, or why it did not run."""

    exporter: str
    files: list[Path] = field(default_factory=list)
    skipped: bool = False
    reason: str | None = None

    def add(self, path: Path) -> None:
        self.files.append(path)

    def to_dict(self) -> dict[str, Any]:
        return {
            "exporter": self.exporter,
            "files": [str(path) for path in self.files],
            "skipped": self.skipped,
            "reason": self.reason,
        }


@runtime_checkable
class TopologyExporter(Protocol):
    """Contract implemented by built-in and third-party adapters."""

    name: str
    description: str
    output_extensions: tuple[str, ...]
    output_patterns: tuple[str, ...]

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        ...


class BaseExporter:
    """Small helper that gives adapters metadata and shared guards."""

    name: str = ""
    description: str = ""
    output_extensions: tuple[str, ...] = ()
    output_patterns: tuple[str, ...] = ()

    def export(self, topology: dict[str, Any], out_dir: Path) -> ExportResult:
        raise NotImplementedError

    def require(self, topology: dict[str, Any], key: str) -> Any:
        if key not in topology:
            raise ExportError(
                f"exporter '{self.name}' requires topology field '{key}'",
                exporter=self.name,
            )
        return topology[key]


__all__ = ["BaseExporter", "ExportError", "ExportResult", "TopologyExporter"]
