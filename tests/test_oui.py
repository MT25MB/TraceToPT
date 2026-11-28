from __future__ import annotations

import json

from tracetopt.discovery.oui import BUNDLED_OUI, load_oui_file, lookup_oui


def test_lookup_oui_known_vendor():
    hint = lookup_oui("00:1B:21:11:22:33")
    assert hint.vendor == "Cisco Systems"
    assert hint.role_hint == "network-equipment"
    assert hint.prefix == "00:1B:21"


def test_lookup_oui_unknown_vendor_abstains():
    hint = lookup_oui("02:00:00:00:00:01")
    assert hint.vendor is None
    assert hint.role_hint is None


def test_lookup_oui_invalid_mac():
    hint = lookup_oui("not-a-mac")
    assert hint.prefix is None


def test_user_supplied_oui_file(tmp_path):
    path = tmp_path / "oui.json"
    path.write_text(
        json.dumps(
            {
                "02-00-00": {
                    "vendor": "Lab Vendor",
                    "role_hint": "server",
                    "device_type": "server",
                }
            }
        ),
        encoding="utf-8",
    )
    table = load_oui_file(path)
    hint = lookup_oui("02:00:00:aa:bb:cc", table)
    assert hint.vendor == "Lab Vendor"
    assert hint.source == "user-supplied"
    assert "02:00:00" not in BUNDLED_OUI
