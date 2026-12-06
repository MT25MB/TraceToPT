from __future__ import annotations

import copy
import json

from tracetopt.packet_tracer import build_wiring_manifest, render_script_commands


def test_manifest_devices_and_cables(topology):
    before = json.dumps(topology, sort_keys=True)
    manifest = build_wiring_manifest(topology)
    assert json.dumps(topology, sort_keys=True) == before  # no input mutation
    assert manifest["schema_version"] == "1.0"
    assert len(manifest["devices"]) == len(topology["nodes"])
    assert len(manifest["cables"]) == len(topology["links"])
    assert "no supported import format" in manifest["note"]
    device_ids = {d["id"] for d in manifest["devices"]}
    for cable in manifest["cables"]:
        assert {ep["device"] for ep in cable["endpoints"]} <= device_ids


def test_manifest_ports_are_unique_per_device(topology):
    manifest = build_wiring_manifest(topology)
    for device in manifest["devices"]:
        names = [p["name"] for p in device["ports"]]
        assert len(names) == len(set(names))
        for port in device["ports"]:
            assert port["peer"] != device["id"]
            assert port["peer_port"]


def test_manifest_embeds_coordinates(topology):
    coords = {"node_local": {"x": 40, "y": 60}}
    manifest = build_wiring_manifest(topology, coordinates=coords)
    local = next(d for d in manifest["devices"] if d["id"] == "node_local")
    assert local["position"] == {"x": 40.0, "y": 60.0, "grid_px": 20}
    assert manifest["layout"]["authoritative"] is True


def test_script_commands_are_annotated(topology):
    manifest = build_wiring_manifest(topology)
    text = render_script_commands(topology, manifest)
    assert "annotated Packet Tracer setup commands" in text
    assert "STEP 1: DEVICES AND PLACEMENT" in text
    assert "STEP 2: CABLES" in text
    assert "STEP 3: DEVICE COMMANDS" in text
    assert "# CABLE " in text
    assert "SIMULATION LIMITS" in text
    assert "REVIEW BEFORE APPLYING" in text


def test_manifest_skips_dangling_links(topology):
    broken = copy.deepcopy(topology)
    broken["links"].append(
        {
            "id": "link_bogus",
            "source": "node_local",
            "target": "missing",
            "type": "l3",
            "evidence": ["test"],
            "confidence": {"score": 0.5, "level": "low", "reasons": []},
        }
    )
    manifest = build_wiring_manifest(broken)
    assert all(cable["id"] != "link_bogus" for cable in manifest["cables"])


def test_script_cable_guidance_matches_cable_type():
    manifest = {
        "devices": [],
        "cables": [
            {
                "id": "cable_serial",
                "type": "Serial DCE",
                "endpoints": [
                    {"device": "r1", "port": "Serial0/0/0"},
                    {"device": "r2", "port": "Serial0/0/0"},
                ],
                "evidence": ["traceroute"],
                "confidence": {"score": 0.6},
            },
            {
                "id": "cable_cross",
                "type": "Copper Crossover",
                "endpoints": [
                    {"device": "pc1", "port": "FastEthernet0"},
                    {"device": "pc2", "port": "FastEthernet0"},
                ],
                "evidence": ["arp"],
                "confidence": {"score": 0.8},
            },
        ],
    }
    text = render_script_commands({"nodes": []}, manifest)
    assert "Set clock rate 64000 on the DCE end" in text
    assert "Use a crossover cable between like device classes" in text
    assert "Use a straight-through copper cable for simulated Ethernet links." not in text


def test_manifest_warns_about_end_device_port_limits(topology):
    manifest = build_wiring_manifest(topology)
    assert any("typically exposes one FastEthernet port" in w for w in manifest["warnings"])
