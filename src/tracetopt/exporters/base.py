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


class ExportValidationError(ExportError):
    """Raised when a topology document cannot be exported safely."""

    def __init__(self, errors: list[str], exporter: str = "") -> None:
        detail = "; ".join(errors)
        super().__init__(f"invalid topology for export: {detail}", exporter=exporter)
        self.errors = errors


def _valid_score(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


#: Characters that are illegal in Windows file names or act as separators.
_UNSAFE_ID_CHARS = set('/\\:*?"<>|')
_WINDOWS_RESERVED = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)


def _unsafe_node_id(value: str) -> str | None:
    """Explain why a node id is unsafe as a file name stem, if it is."""

    if value in {".", ".."}:
        return "is not a valid file name"
    if any(char in _UNSAFE_ID_CHARS or ord(char) < 32 for char in value):
        return (
            "contains path separators, control characters, or characters "
            "reserved on Windows"
        )
    if value.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
        return "is a reserved Windows device name"
    return None


def validate_topology_for_export(topology: Any) -> list[str]:
    """Return clear, ordered errors for a topology document.

    Only fields the exporters rely on are required. Optional fields may be
    absent, but if present they must have a usable shape. This catches manual
    edits such as broken ``canvas_position`` values before any file is written.
    """

    errors: list[str] = []
    if not isinstance(topology, dict):
        return ["topology must be a JSON object"]

    if topology.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'")

    nodes = topology.get("nodes")
    if not isinstance(nodes, list):
        return errors + ["nodes must be an array"]

    ids: set[str] = set()
    for index, node in enumerate(nodes):
        label = f"nodes[{index}]"
        if not isinstance(node, dict):
            errors.append(f"{label} must be an object")
            continue
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            errors.append(f"{label}.id must be a non-empty string")
        elif node_id in ids:
            errors.append(f"duplicate node id: {node_id}")
        else:
            ids.add(node_id)
            unsafe = _unsafe_node_id(node_id)
            if unsafe:
                # Ids become file names in the IOS bundle, so reject traversal.
                errors.append(f"{label}.id {node_id!r} {unsafe}")
        for field_name in ("addresses", "evidence"):
            if field_name in node and not isinstance(node[field_name], list):
                errors.append(f"{label}.{field_name} must be an array")
        confidence = node.get("confidence")
        if confidence is not None:
            if not isinstance(confidence, dict):
                errors.append(f"{label}.confidence must be an object")
            elif "score" in confidence and not _valid_score(confidence["score"]):
                errors.append(f"{label}.confidence.score must be a number from 0 to 1")
        if node.get("pt_mapping") is not None and not isinstance(node["pt_mapping"], dict):
            errors.append(f"{label}.pt_mapping must be an object")
        position = node.get("canvas_position")
        if position is not None:
            if not isinstance(position, dict):
                errors.append(f"{label}.canvas_position must be an object")
            elif not _numeric(position.get("x")) or not _numeric(position.get("y")):
                errors.append(f"{label}.canvas_position needs numeric x and y")
            elif "tier" in position and (
                not isinstance(position["tier"], int)
                or isinstance(position["tier"], bool)
                or not 0 <= position["tier"] <= 3
            ):
                errors.append(f"{label}.canvas_position.tier must be 0 to 3")

    links = topology.get("links")
    if links is None:
        links = []
    if not isinstance(links, list):
        errors.append("links must be an array")
    else:
        for index, link in enumerate(links):
            label = f"links[{index}]"
            if not isinstance(link, dict):
                errors.append(f"{label} must be an object")
                continue
            for endpoint in ("source", "target"):
                value = link.get(endpoint)
                if not isinstance(value, str) or value not in ids:
                    errors.append(f"{label}.{endpoint} must reference an existing node id")
            confidence = link.get("confidence")
            if confidence is not None:
                if not isinstance(confidence, dict):
                    errors.append(f"{label}.confidence must be an object")
                elif "score" in confidence and not _valid_score(confidence["score"]):
                    errors.append(f"{label}.confidence.score must be a number from 0 to 1")
            if "evidence" in link and not isinstance(link["evidence"], list):
                errors.append(f"{label}.evidence must be an array")

    if "warnings" in topology and not isinstance(topology["warnings"], list):
        errors.append("warnings must be an array")
    for field_name in ("source", "summary", "refinement_meta"):
        if field_name in topology and not isinstance(topology[field_name], dict):
            errors.append(f"{field_name} must be an object")

    validation = topology.get("_validation")
    if validation is not None:
        if not isinstance(validation, dict):
            errors.append("_validation must be an object")
        else:
            for field_name in ("checks", "discrepancies"):
                if field_name in validation and not isinstance(validation[field_name], list):
                    errors.append(f"_validation.{field_name} must be an array")

    coordinates = topology.get("_coordinates")
    if coordinates is not None:
        if not isinstance(coordinates, dict):
            errors.append("_coordinates must be an object")
        else:
            for node_id, position in coordinates.items():
                if node_id not in ids:
                    errors.append(f"_coordinates.{node_id} does not match any node id")
                if (
                    not isinstance(position, dict)
                    or not _numeric(position.get("x"))
                    or not _numeric(position.get("y"))
                ):
                    errors.append(f"_coordinates.{node_id} needs numeric x and y")

    return errors


def require_exportable_topology(topology: Any, exporter: str = "") -> dict[str, Any]:
    """Validate a topology and raise one error with all problems listed."""

    errors = validate_topology_for_export(topology)
    if errors:
        raise ExportValidationError(errors, exporter=exporter)
    return topology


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


__all__ = [
    "BaseExporter",
    "ExportError",
    "ExportResult",
    "ExportValidationError",
    "TopologyExporter",
    "require_exportable_topology",
    "validate_topology_for_export",
]
