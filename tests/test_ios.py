from __future__ import annotations

from tracetopt.ios import config_for_node, generate_ios_configs, join_ios_configs


def test_gateway_router_config(topology):
    gateway = next(n for n in topology["nodes"] if n["role"] == "gateway")
    config = config_for_node(topology, gateway)
    assert "REVIEW BEFORE APPLYING" in config
    assert config.startswith("! ======")
    assert "hostname TT-" in config
    assert "interface GigabitEthernet0/0" in config
    assert "ip address 192.168.1.1 255.255.255.0" in config
    assert "no shutdown" in config
    assert "write memory" in config
    # Only the gateway's IP was observed (from the route), so its mask is an
    # explicit assumption rather than a fabricated fact.
    assert "ASSUMPTION: no prefix was observed" in config


def test_local_host_config_has_default_route(topology):
    local = next(n for n in topology["nodes"] if n["id"] == "node_local")
    config = config_for_node(topology, local)
    assert "ip route 0.0.0.0 0.0.0.0 192.168.1.1" in config
    assert "ip address 192.168.1.10 255.255.255.0" in config


def test_switch_and_l3_hop_configs(topology):
    configs = generate_ios_configs(topology)
    assert set(configs) == {n["id"] for n in topology["nodes"]}
    hop = next(n for n in topology["nodes"] if n["role"] == "l3_hop")
    assert "ip address" in configs[hop["id"]]
    combined = join_ios_configs(topology, configs)
    assert combined.count("REVIEW BEFORE APPLYING") == len(topology["nodes"])


def test_dual_homed_host_uses_first_non_loopback_address():
    node = {
        "id": "node_local",
        "label": "dual-homed host",
        "role": "host",
        "addresses": ["127.0.0.1/8", "192.0.2.10/24", "198.51.100.10/24"],
        "mac": None,
        "evidence": [],
        "vendor_hint": {},
        "confidence": {"score": 1.0, "level": "high", "reasons": []},
        "pt_mapping": {"device_type": "pc", "interface_hint": "FastEthernet0", "role": "host"},
    }
    config = config_for_node({"nodes": [node], "links": [], "source": {}}, node)
    assert "ip address 192.0.2.10 255.255.255.0" in config
    assert "127.0.0.1" not in config


def test_switch_config_uses_switchport_commands():
    switch = {
        "id": "node_switch",
        "label": "lab switch",
        "role": "l2_neighbor",
        "addresses": ["192.0.2.2/24"],
        "mac": "00:1b:21:00:00:02",
        "evidence": ["arp"],
        "vendor_hint": {"vendor": "Cisco Systems"},
        "confidence": {"score": 0.85, "level": "high", "reasons": []},
        "pt_mapping": {
            "device_type": "switch",
            "pt_model": "2960-24TT",
            "interface_hint": "FastEthernet0/1",
            "role": "l2_neighbor",
        },
    }
    config = config_for_node({"nodes": [switch], "links": [], "source": {}}, switch)
    assert "interface FastEthernet0/1" in config
    assert "switchport mode access" in config
    assert "spanning-tree portfast" in config


def test_missing_prefix_gets_assumption_comment():
    node = {
        "id": "n1",
        "label": "lab PC",
        "role": "host",
        "addresses": ["203.0.113.5"],
        "mac": None,
        "evidence": [],
        "vendor_hint": {},
        "confidence": {"score": 0.7, "level": "medium", "reasons": []},
        "pt_mapping": {"device_type": "pc", "interface_hint": "FastEthernet0", "role": "host"},
    }
    config = config_for_node({"nodes": [node], "links": [], "source": {}}, node)
    assert "ip address 203.0.113.5 255.255.255.0" in config
    assert "ASSUMPTION: /24 assumed" in config
