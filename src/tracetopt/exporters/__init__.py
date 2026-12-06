"""Exporter registry and loader.

Core modules produce a topology document. Exporters turn that document into
files, and can be added without touching discovery, validation, or IOS code.
Built-in adapters are registered here; third-party adapters can register at
runtime or through the ``tracetopt.exporters`` entry-point group.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .base import (
    BaseExporter,
    ExportError,
    ExportResult,
    ExportValidationError,
    TopologyExporter,
    require_exportable_topology,
)
from .ios_bundle import IosBundleExporter
from .json_bundle import JsonBundleExporter
from .manifest import ManifestExporter

_REGISTRY: dict[str, TopologyExporter] = {}


class ExporterNotFound(ExportError):
    """Raised when an exporter name is not registered."""

    def __init__(self, name: str, available: Iterable[str]) -> None:
        options = ", ".join(sorted(available)) or "none"
        super().__init__(
            f"unknown exporter '{name}'; available: {options}",
            exporter=name,
        )


def register(exporter: TopologyExporter | type[TopologyExporter]) -> TopologyExporter:
    """Register an exporter instance or class and return the instance."""

    instance = exporter() if isinstance(exporter, type) else exporter
    for attribute in (
        "name",
        "description",
        "output_extensions",
        "output_patterns",
        "export",
    ):
        if not hasattr(instance, attribute):
            raise ExportError(
                f"exporter is missing required attribute '{attribute}'",
                exporter=getattr(instance, "name", ""),
            )
    if not instance.name or not isinstance(instance.name, str):
        raise ExportError("exporter name must be a non-empty string")
    _REGISTRY[instance.name] = instance
    return instance


def unregister(name: str) -> None:
    """Remove a registered exporter. Unknown names are ignored."""

    _REGISTRY.pop(name, None)


def get_exporter(name: str) -> TopologyExporter:
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise ExporterNotFound(name, _REGISTRY) from exc


def available_exporters() -> list[str]:
    """Return registered exporter names in a stable order."""

    return sorted(_REGISTRY)


def load_entry_points() -> list[str]:
    """Load optional third-party exporters. Failures are reported, not fatal."""

    from importlib.metadata import entry_points

    loaded: list[str] = []
    try:
        discovered = entry_points()
        entries = (
            discovered.select(group="tracetopt.exporters")
            if hasattr(discovered, "select")
            else discovered.get("tracetopt.exporters", [])
        )
    except Exception:  # noqa: BLE001 - optional plugin discovery must not block a run
        return loaded
    for entry in entries:
        try:
            register(entry.load())
        except Exception as exc:  # noqa: BLE001 - third-party loading is untrusted
            loaded.append(f"failed:{getattr(entry, 'name', '?')}:{type(exc).__name__}")
            continue
        loaded.append(getattr(entry, "name", "?"))
    return loaded


def load_exporters(
    names: Iterable[str],
) -> tuple[list[TopologyExporter], list[ExportError]]:
    """Resolve exporter names, collecting errors instead of raising them."""

    adapters: list[TopologyExporter] = []
    errors: list[ExportError] = []
    for name in names:
        try:
            adapters.append(get_exporter(name))
        except ExportError as exc:
            errors.append(exc)
    return adapters, errors


def run_exporters(
    names: Iterable[str],
    topology: dict[str, Any],
    out_dir: Path,
) -> list[ExportResult]:
    """Run exporters in order, recording skips instead of aborting the batch."""

    require_exportable_topology(topology)
    results: list[ExportResult] = []
    for name in names:
        try:
            exporter = get_exporter(name)
        except ExportError as exc:
            results.append(ExportResult(exporter=name, skipped=True, reason=str(exc)))
            continue
        try:
            results.append(exporter.export(topology, out_dir))
        except ExportError as exc:
            results.append(
                ExportResult(exporter=name, skipped=True, reason=str(exc))
            )
        except Exception as exc:  # noqa: BLE001 - one adapter must not stop the batch
            results.append(
                ExportResult(
                    exporter=name,
                    skipped=True,
                    reason=f"exporter failed: {type(exc).__name__}: {exc}",
                )
            )
    return results


for _adapter in (ManifestExporter, IosBundleExporter, JsonBundleExporter):
    register(_adapter)
load_entry_points()

__all__ = [
    "BaseExporter",
    "ExportError",
    "ExportResult",
    "ExportValidationError",
    "ExporterNotFound",
    "TopologyExporter",
    "available_exporters",
    "get_exporter",
    "load_entry_points",
    "load_exporters",
    "register",
    "require_exportable_topology",
    "run_exporters",
    "unregister",
]
