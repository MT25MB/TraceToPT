from __future__ import annotations

import copy
import io
import json

import pytest

from tracetopt.refine import (
    ALLOWED_CABLE_TYPES,
    ALLOWED_PT_MODELS,
    GRID,
    LlmClient,
    RefinementError,
    link_needs_refinement,
    node_needs_refinement,
    raw_fingerprint,
    refine_topology,
    render_refinement_report,
    rules_for_link,
    rules_for_node,
    rules_layout,
    validate_refinement_proposal,
)
from tracetopt.topology import validate_topology_schema

ENV_KEYS = [
    "TRACETOPT_LLM_BASE_URL",
    "TRACETOPT_LLM_API_KEY",
    "TRACETOPT_LLM_MODEL",
    "TRACETOPT_LLM_TIMEOUT",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
]


@pytest.fixture(autouse=True)
def no_llm_env(monkeypatch):
    """All refinement tests start from a clean environment."""

    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


class FakeClient:
    def __init__(self, proposal=None, error=None, available=True, model="fake-model"):
        self.proposal = proposal or {}
        self.error = error
        self.available = available
        self.model = model
        self.payload = None

    def propose(self, payload):
        self.payload = payload
        if self.error:
            raise self.error
        return self.proposal


def test_rules_fallback_when_no_endpoint(topology):
    refined = refine_topology(topology)
    meta = refined["refinement_meta"]
    assert meta["mode"] == "rules"
    assert meta["llm_endpoint_configured"] is False
    assert any("No LLM endpoint configured" in w for w in meta["warnings"])
    assert meta["raw_topology_sha256"] == raw_fingerprint(topology)
    assert meta["targets"]["nodes"]
    assert meta["proposal_count"] > 0


def test_raw_telemetry_and_original_fields_are_preserved(topology):
    refined = refine_topology(topology)
    assert refined["source"] == topology["source"]
    assert validate_topology_schema(refined) == []
    assert [n["id"] for n in refined["nodes"]] == [n["id"] for n in topology["nodes"]]
    assert [l["id"] for l in refined["links"]] == [l["id"] for l in topology["links"]]
    for original, updated in zip(topology["nodes"], refined["nodes"]):
        for field in ("addresses", "mac", "evidence", "confidence", "pt_mapping", "vendor_hint"):
            assert updated[field] == original[field]
        assert "evidence" not in updated.get("inferred", {})
    for original, updated in zip(topology["links"], refined["links"]):
        assert updated["evidence"] == original["evidence"]
        assert updated["confidence"] == original["confidence"]


def test_inferred_fields_are_clearly_marked(topology):
    refined = refine_topology(topology)
    for node in refined["nodes"]:
        for field, proposal in (node.get("inferred") or {}).items():
            assert set(proposal) >= {"value", "source", "confidence", "rationale"}
            assert proposal["source"] == "rules"
            assert 0 <= proposal["confidence"] <= 1
            assert proposal["rationale"]
            if field == "canvas_position":
                value = proposal["value"]
                assert value["x"] % GRID == 0 and value["y"] % GRID == 0
                assert 0 <= value["tier"] <= 3
            if field == "pt_model":
                assert proposal["value"] in ALLOWED_PT_MODELS
    for link in refined["links"]:
        for proposal in (link.get("inferred") or {}).values():
            assert proposal["source"] == "rules"
            if "cable_type" in (link.get("inferred") or {}):
                assert link["inferred"]["cable_type"]["value"] in ALLOWED_CABLE_TYPES


def test_target_selection_skips_high_confidence_nodes():
    strong = {
        "id": "node_gw",
        "role": "gateway",
        "confidence": {"score": 1.0, "level": "high", "reasons": []},
        "pt_mapping": {"device_type": "router"},
        "vendor_hint": {"vendor": "Cisco Systems", "role_hint": "network-equipment"},
    }
    weak = {
        "id": "node_hop",
        "role": "l3_hop",
        "confidence": {"score": 0.55, "level": "low", "reasons": []},
        "pt_mapping": {"device_type": "router"},
        "vendor_hint": {},
    }
    assert node_needs_refinement(strong) is False
    assert node_needs_refinement(weak) is True
    refined = refine_topology({"nodes": [strong, weak], "links": [], "source": {}})
    assert "inferred" not in refined["nodes"][0]
    assert "inferred" in refined["nodes"][1]


def test_llm_proposals_are_merged_and_invalid_values_ignored(topology):
    target_node = next(n for n in topology["nodes"] if node_needs_refinement(n))
    target_link = next(l for l in topology["links"] if link_needs_refinement(l))
    proposal = {
        "nodes": {
            target_node["id"]: {"pt_model": "Server-PT", "ios_comment": "! REVIEW: LLM comment"},
        },
        "links": {target_link["id"]: {"cable_type": "Fiber"}},
        "positions": {target_node["id"]: {"x": 33, "y": 47, "tier": 2}},
    }
    client = FakeClient(proposal)
    refined = refine_topology(topology, client=client)
    meta = refined["refinement_meta"]
    assert meta["mode"] == "llm"
    assert meta["llm_proposals_applied"] == 4
    assert client.payload["allowed_pt_models"] == list(ALLOWED_PT_MODELS)
    updated = next(n for n in refined["nodes"] if n["id"] == target_node["id"])
    assert updated["inferred"]["pt_model"]["source"] == "llm"
    assert updated["inferred"]["pt_model"]["value"] == "Server-PT"
    assert updated["inferred"]["ios_comment"]["value"] == "! REVIEW: LLM comment"
    assert updated["inferred"]["canvas_position"]["value"] == {"x": 40, "y": 40, "tier": 2}
    updated_link = next(l for l in refined["links"] if l["id"] == target_link["id"])
    assert updated_link["inferred"]["cable_type"]["value"] == "Fiber"


def test_invalid_llm_values_keep_rules_baseline(topology):
    target = next(n for n in topology["nodes"] if node_needs_refinement(n))
    proposal = {
        "nodes": {target["id"]: {"pt_model": "MadeUpModel-9000"}},
        "links": {},
        "positions": {},
    }
    refined = refine_topology(topology, client=FakeClient(proposal))
    meta = refined["refinement_meta"]
    assert meta["mode"] == "rules-fallback"
    assert meta["llm_proposals_applied"] == 0
    assert meta["llm_validation"]["errors"]
    updated = next(n for n in refined["nodes"] if n["id"] == target["id"])
    assert updated["inferred"]["pt_model"]["source"] == "rules"


def test_unknown_ids_are_rejected(topology):
    proposal = {
        "nodes": {"node_that_does_not_exist": {"pt_model": "2911"}},
        "links": {},
        "positions": {},
    }
    result = validate_refinement_proposal(proposal, topology)
    assert result["valid"] is False
    assert any("unknown node id" in e for e in result["errors"])


def test_llm_failure_falls_back_to_rules(topology):
    client = FakeClient(error=ConnectionError("endpoint down"))
    refined = refine_topology(topology, client=client)
    assert refined["refinement_meta"]["mode"] == "rules-fallback"
    assert any("LLM refinement failed" in w for w in refined["refinement_meta"]["warnings"])
    assert validate_topology_schema(refined) == []


def test_llm_refinement_error_falls_back(topology):
    client = FakeClient(error=RefinementError("bad JSON"))
    refined = refine_topology(topology, client=client)
    assert refined["refinement_meta"]["mode"] == "rules-fallback"
    assert any("bad JSON" in w for w in refined["refinement_meta"]["warnings"])
    assert refined["source"] == topology["source"]


def test_unavailable_client_uses_rules(topology):
    refined = refine_topology(topology, client=FakeClient(available=False))
    assert refined["refinement_meta"]["mode"] == "rules"
    assert refined["refinement_meta"]["llm_endpoint_configured"] is False


def test_no_llm_flag_disables_configured_endpoint(topology, monkeypatch):
    monkeypatch.setenv("TRACETOPT_LLM_BASE_URL", "http://localhost:11434/v1")
    refined = refine_topology(topology, llm_enabled=False)
    assert refined["refinement_meta"]["mode"] == "rules"
    assert refined["refinement_meta"]["llm_endpoint_configured"] is False


def test_llm_client_from_env(monkeypatch):
    monkeypatch.setenv("TRACETOPT_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("TRACETOPT_LLM_MODEL", "llama3.2")
    monkeypatch.setenv("TRACETOPT_LLM_API_KEY", "secret")
    monkeypatch.setenv("TRACETOPT_LLM_TIMEOUT", "7")
    client = LlmClient.from_env()
    assert client and client.available
    assert client.base_url == "http://localhost:11434/v1"
    assert client.model == "llama3.2"
    assert client.api_key == "secret"
    assert client.timeout == 7.0


def test_llm_client_env_aliases_and_bad_timeout(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("OPENAI_MODEL", "small-model")
    monkeypatch.setenv("TRACETOPT_LLM_TIMEOUT", "not-a-number")
    client = LlmClient.from_env()
    assert client and client.base_url == "https://api.example.com/v1"
    assert client.model == "small-model"
    assert client.timeout == 20.0


def test_llm_client_absent_without_env():
    assert LlmClient.from_env() is None


def test_llm_client_request_uses_openai_compatible_payload(monkeypatch):
    captured = {}

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()
            return False

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse(
            json.dumps(
                {"choices": [{"message": {"content": '```json\n{"nodes": {}}\n```'}}]}
            ).encode("utf-8")
        )

    monkeypatch.setattr("tracetopt.refine.urllib.request.urlopen", fake_urlopen)
    client = LlmClient(base_url="http://localhost:11434/v1/", model="llama3.2", api_key="k", timeout=3)
    result = client.propose({"nodes": [], "links": []})
    assert result == {"nodes": {}}
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert captured["body"]["model"] == "llama3.2"
    assert captured["body"]["response_format"] == {"type": "json_object"}
    assert captured["headers"].get("Authorization") == "Bearer k"
    assert captured["timeout"] == 3


def test_llm_client_invalid_json_raises_refinement_error(monkeypatch):
    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        "tracetopt.refine.urllib.request.urlopen",
        lambda request, timeout=None: FakeResponse(b"not json at all"),
    )
    client = LlmClient(base_url="http://localhost:11434/v1")
    with pytest.raises(RefinementError):
        client.propose({"nodes": []})


def test_rules_for_node_and_link_are_deterministic(topology):
    node = topology["nodes"][0]
    first, second = rules_for_node(node), rules_for_node(node)
    assert first == second
    assert first["ios_comment"]["value"].startswith("! ")
    link = topology["links"][0]
    assert rules_for_link(topology, link) == rules_for_link(topology, link)


def test_cable_rules_for_like_devices_and_routers():
    nodes = [
        {
            "id": "pc1",
            "role": "host",
            "pt_mapping": {"device_type": "pc"},
            "confidence": {"score": 0.5},
        },
        {
            "id": "pc2",
            "role": "l2_neighbor",
            "pt_mapping": {"device_type": "pc"},
            "confidence": {"score": 0.7},
        },
        {
            "id": "r1",
            "role": "route_next_hop",
            "pt_mapping": {"device_type": "router"},
            "confidence": {"score": 0.7},
        },
        {
            "id": "r2",
            "role": "l3_hop",
            "pt_mapping": {"device_type": "router"},
            "confidence": {"score": 0.55},
        },
    ]
    ethernet = {
        "id": "l1",
        "source": "pc1",
        "target": "pc2",
        "type": "ethernet",
        "confidence": {"score": 0.95},
    }
    wan = {
        "id": "l2",
        "source": "r1",
        "target": "r2",
        "type": "l3",
        "confidence": {"score": 0.55},
    }
    graph = {"nodes": nodes, "links": [ethernet, wan]}
    assert rules_for_link(graph, ethernet)["cable_type"]["value"] == "Copper Crossover"
    assert rules_for_link(graph, wan)["cable_type"]["value"] == "Serial DCE"
    assert link_needs_refinement(ethernet) is False  # high-confidence ethernet link
    assert link_needs_refinement(wan) is True


def test_layout_is_tiered_and_grid_snapped(topology):
    ids = {n["id"] for n in topology["nodes"]}
    layout = rules_layout(topology, ids)
    assert set(layout) == ids
    for position in layout.values():
        assert position["x"] % GRID == 0 and position["y"] % GRID == 0
    tiers = {p["tier"] for p in layout.values()}
    assert tiers <= {0, 1, 2, 3}


def test_refinement_report_contains_inferred_summary(topology):
    refined = refine_topology(topology)
    report = render_refinement_report(refined)
    assert "# TraceToPT refinement report" in report
    assert "Mode: **rules**" in report
    assert "Raw topology SHA-256" in report
    assert "## Nodes" in report and "## Links" in report
    assert "inferred proposals" in report


def test_refinement_does_not_mutate_input(topology):
    before = json.dumps(topology, sort_keys=True)
    refine_topology(topology)
    assert json.dumps(topology, sort_keys=True) == before
