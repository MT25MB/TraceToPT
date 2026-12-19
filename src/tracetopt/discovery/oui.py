"""MAC OUI vendor and coarse role hints.

IMPORTANT: an OUI identifies the manufacturer that *allocated* the first three
bytes of a MAC address.  It does not prove a device model or a network role.
This bundled table is a small illustrative sample, not the authoritative IEEE
registry.  Use ``--oui-file`` to supply a fuller mapping you maintain yourself.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..models import OuiHint
from .arp import normalise_mac


def _normalise_prefix(value: str) -> str | None:
    """Accept a three-octet OUI prefix (or a full MAC) and return the prefix."""

    parts = re.findall(r"[0-9a-fA-F]{2}", value)
    if len(parts) < 3:
        return None
    return ":".join(p.lower() for p in parts[:3]).upper()


class OuiFileError(ValueError):
    """An OUI file has valid JSON but the wrong shape."""


@dataclass(frozen=True)
class OuiEntry:
    vendor: str
    role_hint: str
    device_type: str


#: Curated sample.  Prefixes are upper-case colon-separated, three octets.
BUNDLED_OUI: dict[str, OuiEntry] = {
    "00:1B:21": OuiEntry("Cisco Systems", "network-equipment", "router"),
    "00:1E:13": OuiEntry("Cisco Systems", "network-equipment", "router"),
    "00:23:04": OuiEntry("Cisco Systems", "network-equipment", "switch"),
    "00:50:0B": OuiEntry("Cisco Systems", "network-equipment", "router"),
    "00:0C:29": OuiEntry("VMware", "virtual-machine", "server"),
    "00:05:69": OuiEntry("VMware", "virtual-machine", "server"),
    "00:15:5D": OuiEntry("Microsoft", "virtual-machine", "server"),
    "00:1A:4B": OuiEntry("Apple", "endpoint", "pc"),
    "00:1B:63": OuiEntry("Apple", "endpoint", "pc"),
    "00:25:00": OuiEntry("Apple", "endpoint", "pc"),
    "00:14:4F": OuiEntry("Dell", "server", "server"),
    "00:24:BE": OuiEntry("Dell", "endpoint", "pc"),
    "00:19:D1": OuiEntry("Intel", "endpoint", "pc"),
    "00:26:B9": OuiEntry("Intel", "endpoint", "pc"),
    "00:E0:4C": OuiEntry("Realtek", "endpoint", "pc"),
    "00:11:32": OuiEntry("Synology", "server", "server"),
    "00:1B:78": OuiEntry("Hewlett Packard", "network-equipment", "switch"),
    "00:1E:67": OuiEntry("Hewlett Packard", "network-equipment", "switch"),
    "00:25:B3": OuiEntry("Dell", "server", "server"),
    "00:1E:68": OuiEntry("Juniper Networks", "network-equipment", "router"),
}


def lookup_oui(
    mac: str | None,
    table: Mapping[str, OuiEntry] | None = None,
) -> OuiHint:
    """Look up a MAC in the OUI table; abstain when there is no match."""

    normalised = normalise_mac(mac)
    if not normalised:
        return OuiHint()
    prefix = normalised[:8].upper()
    source_table = table if table is not None else BUNDLED_OUI
    entry = source_table.get(prefix)
    if entry is None:
        return OuiHint(prefix=prefix)
    return OuiHint(
        prefix=prefix,
        vendor=entry.vendor,
        role_hint=entry.role_hint,
        device_type=entry.device_type,
        source="bundled-sample" if table is None else "user-supplied",
    )


def load_oui_file(path: str | Path) -> dict[str, OuiEntry]:
    """Load a user-supplied OUI mapping from JSON.

    Expected shape::

        {"00:11:22": {"vendor": "Acme", "role_hint": "endpoint",
                      "device_type": "pc"}}
    """

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise OuiFileError("OUI file must contain a JSON object")
    result: dict[str, OuiEntry] = {}
    for raw_prefix, raw_entry in data.items():
        prefix = _normalise_prefix(str(raw_prefix))
        if not prefix:
            continue
        if not isinstance(raw_entry, dict):
            continue
        result[prefix] = OuiEntry(
            vendor=str(raw_entry.get("vendor", "Unknown")),
            role_hint=str(raw_entry.get("role_hint", "unknown")),
            device_type=str(raw_entry.get("device_type", "unknown")),
        )
    return result


__all__ = ["BUNDLED_OUI", "OuiEntry", "load_oui_file", "lookup_oui"]
