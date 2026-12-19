"""Data models shared by discovery, analysis and export stages.

All models are plain dataclasses so ``dataclasses.asdict`` produces JSON-ready
dictionaries.  Values are deliberately kept as strings (rather than
``ipaddress`` objects) to make serialisation deterministic.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


class DiscoveryFileError(ValueError):
    """discovery.json has valid JSON but the wrong shape."""


@dataclass(frozen=True)
class Interface:
    name: str
    addresses: list[str] = field(default_factory=list)  # e.g. "192.168.1.10/24"
    mac: str | None = None
    mtu: int | None = None
    oper_state: str | None = None


@dataclass(frozen=True)
class Route:
    destination: str
    via: str | None = None
    dev: str | None = None
    metric: int = 0
    protocol: str | None = None
    scope: str | None = None

    @property
    def is_default(self) -> bool:
        return self.destination in {"0.0.0.0/0", "default"}


@dataclass(frozen=True)
class Neighbor:
    ipv4: str
    mac: str
    dev: str | None = None
    state: str | None = None


@dataclass(frozen=True)
class TraceHop:
    ttl: int
    address: str | None = None
    rtt_ms: float | None = None
    name: str | None = None


@dataclass(frozen=True)
class TraceResult:
    target: str
    hops: list[TraceHop] = field(default_factory=list)
    completed: bool = False
    command: str | None = None
    error: str | None = None

    @property
    def addresses(self) -> list[str]:
        return [hop.address for hop in self.hops if hop.address]


@dataclass(frozen=True)
class OuiHint:
    prefix: str | None = None
    vendor: str | None = None
    role_hint: str | None = None
    device_type: str | None = None
    source: str = "bundled-sample"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HostInfo:
    hostname: str
    platform: str
    python_version: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Observations:
    """Complete raw output of the discovery stage."""

    host: HostInfo
    interfaces: list[Interface] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    neighbors: list[Neighbor] = field(default_factory=list)
    traces: list[TraceResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "host": self.host.to_dict(),
            "interfaces": [asdict(i) for i in self.interfaces],
            "routes": [asdict(r) for r in self.routes],
            "neighbors": [asdict(n) for n in self.neighbors],
            "traces": [asdict(t) for t in self.traces],
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Observations:
        """Rehydrate observations written by ``to_dict`` (used by the CLI).

        Raises ``ValueError`` with the field name when a hand-edited file has
        the wrong shape, instead of failing later with an ``AttributeError``.
        """

        if not isinstance(data, dict):
            raise DiscoveryFileError("discovery.json must contain a JSON object")
        host_raw = data.get("host") or {}
        if not isinstance(host_raw, dict):
            raise DiscoveryFileError("discovery.json field 'host' must be an object")
        host = HostInfo(
            hostname=str(host_raw.get("hostname", "unknown-host")),
            platform=str(host_raw.get("platform", "unknown")),
            python_version=str(host_raw.get("python_version", "")),
        )
        warnings = data.get("warnings") or []
        if not isinstance(warnings, list) or any(not isinstance(w, str) for w in warnings):
            raise ValueError("discovery.json field 'warnings' must be an array of strings")
        return cls(
            host=host,
            interfaces=[Interface(**{k: v for k, v in item.items() if k in Interface.__dataclass_fields__})
                        for item in _object_list(data, "interfaces")],
            routes=[Route(**{k: v for k, v in item.items() if k in Route.__dataclass_fields__})
                    for item in _object_list(data, "routes")],
            neighbors=[Neighbor(**{k: v for k, v in item.items() if k in Neighbor.__dataclass_fields__})
                       for item in _object_list(data, "neighbors")],
            traces=[_trace_from_dict(item) for item in _object_list(data, "traces")],
            warnings=warnings,
        )


def _object_list(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Return an array of objects from discovery.json or raise ValueError."""

    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"discovery.json field '{key}' must be an array of objects")
    return value


def _trace_from_dict(item: dict[str, Any]) -> TraceResult:
    hops_raw = item.get("hops") or []
    if not isinstance(hops_raw, list) or any(not isinstance(hop, dict) for hop in hops_raw):
        raise ValueError("discovery.json trace field 'hops' must be an array of objects")
    hops = [
        TraceHop(
            ttl=int(h.get("ttl", 0)),
            address=h.get("address"),
            rtt_ms=h.get("rtt_ms"),
            name=h.get("name"),
        )
        for h in hops_raw
    ]
    return TraceResult(
        target=str(item.get("target", "")),
        hops=hops,
        completed=bool(item.get("completed", False)),
        command=item.get("command"),
        error=item.get("error"),
    )


def confidence(score: float, reasons: list[str]) -> dict[str, Any]:
    """Build the confidence block attached to nodes, links and checks."""

    score = max(0.0, min(1.0, round(float(score), 2)))
    if score >= 0.85:
        level = "high"
    elif score >= 0.60:
        level = "medium"
    else:
        level = "low"
    return {"score": score, "level": level, "reasons": list(reasons)}
