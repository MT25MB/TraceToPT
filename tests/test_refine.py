from __future__ import annotations

import copy
import io
import json
import urllib.error
from pathlib import Path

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
from tracetopt.discovery.runner import CommandResult
from tracetopt.topology import validate_topology_schema
from tracetopt.validation import validate_topology
from tests.conftest import FakeRunner

ENV_KEYS = [
    "TRACETOPT_LLM_BASE_URL",
    "TRACETOPT_LLM_API_KEY",
    "TRACETOPT_LLM_MODEL",
    "TRACETOPT_LLM_TIMEOUT",
    "TRACETOPT_LLM_API_KEYS",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_API_KEYS",
    "OPENROUTER_BASE_URL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_API_KEYS",
    "GEMINI_BASE_URL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_API_KEYS",
    "GOOGLE_BASE_URL",
    "GOOGLE_API_KEY",
    "GOOGLE_MODEL",
    "GOOGLE_API_KEYS",
    "GROQ_BASE_URL",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "GROQ_API_KEYS",
    "CEREBRAS_BASE_URL",
    "CEREBRAS_API_KEY",
    "CEREBRAS_MODEL",
    "CEREBRAS_API_KEYS",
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


@pytest.mark.parametrize(
    "key_env, model_env, expected_base",
    [
        ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "https://openrouter.ai/api/v1"),
        (
            "GEMINI_API_KEY",
            "GEMINI_MODEL",
            "https://generativelanguage.googleapis.com/v1beta/openai",
        ),
        (
            "GOOGLE_API_KEY",
            "GOOGLE_MODEL",
            "https://generativelanguage.googleapis.com/v1beta/openai",
        ),
        ("GROQ_API_KEY", "GROQ_MODEL", "https://api.groq.com/openai/v1"),
        ("CEREBRAS_API_KEY", "CEREBRAS_MODEL", "https://api.cerebras.ai/v1"),
    ],
)
def test_provider_keys_select_openai_compatible_endpoint(
    monkeypatch, key_env, model_env, expected_base
):
    monkeypatch.setenv(key_env, "provider-key")
    monkeypatch.setenv(model_env, "provider-model")
    client = LlmClient.from_env()
    assert client is not None
    assert client.base_url == expected_base
    assert client.api_key == "provider-key"
    assert client.model == "provider-model"


def test_explicit_base_url_wins_over_provider_preset(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://custom.example/v1")
    monkeypatch.setenv("GROQ_API_KEY", "provider-key")
    client = LlmClient.from_env()
    assert client and client.base_url == "https://custom.example/v1"
    assert client.api_key == "provider-key"


def test_provider_key_without_model_uses_default(monkeypatch):
    monkeypatch.setenv("CEREBRAS_API_KEY", "provider-key")
    client = LlmClient.from_env()
    assert client and client.model == "llama3.2"


def test_refinement_preserves_json_schema_shape(topology):
    refined = refine_topology(topology)
    assert set(refined) == set(topology) | {"refinement_meta"}
    for key, value in topology.items():
        if key not in {"nodes", "links"}:
            assert refined[key] == value
    for original, updated in zip(topology["nodes"], refined["nodes"]):
        assert set(updated) == set(original) | ({"inferred"} if "inferred" in updated else set())
        for key, value in original.items():
            assert updated[key] == value
    for original, updated in zip(topology["links"], refined["links"]):
        assert set(updated) == set(original) | ({"inferred"} if "inferred" in updated else set())
        for key, value in original.items():
            assert updated[key] == value
    assert validate_topology_schema(refined) == []
    assert json.loads(json.dumps(refined, sort_keys=True)) == refined


def test_refinement_preserves_confidence_scores(topology):
    refined = refine_topology(topology)
    for original, updated in zip(topology["nodes"], refined["nodes"]):
        assert updated["confidence"] == original["confidence"]
    for original, updated in zip(topology["links"], refined["links"]):
        assert updated["confidence"] == original["confidence"]


def _gateway_reachability_graph():
    return {
        "schema_version": "1.0",
        "generated_at": "fixed",
        "warnings": [],
        "source": {
            "host": {},
            "interfaces": [{"name": "eth0"}],
            "routes": [
                {
                    "destination": "0.0.0.0/0",
                    "via": "192.0.2.1",
                    "dev": "eth0",
                    "metric": 10,
                }
            ],
            "traces": [],
            "trace_hops": [],
        },
        "nodes": [
            {
                "id": "node_local",
                "label": "host",
                "role": "host",
                "addresses": ["192.0.2.10/24"],
                "mac": None,
                "evidence": [],
                "vendor_hint": {},
                "confidence": {"score": 1.0, "level": "high", "reasons": []},
                "pt_mapping": {
                    "device_type": "pc",
                    "pt_model": "PC-PT",
                    "interface_hint": "FastEthernet0",
                    "role": "host",
                },
            },
            {
                "id": "node_peer",
                "label": "peer",
                "role": "l2_neighbor",
                "addresses": ["192.0.2.20"],
                "mac": None,
                "evidence": ["arp"],
                "vendor_hint": {},
                "confidence": {"score": 0.60, "level": "medium", "reasons": []},
                "pt_mapping": {
                    "device_type": "switch",
                    "pt_model": "2960-24TT",
                    "interface_hint": "FastEthernet0/1",
                    "role": "l2_neighbor",
                },
            },
        ],
        "links": [],
    }


def test_gateway_and_reachability_discrepancies_survive_refinement():
    graph = _gateway_reachability_graph()
    refined = refine_topology(graph, llm_enabled=False)
    runner = FakeRunner(
        {
            "ping -c 1 -W 1 192.0.2.20": CommandResult(
                stdout="1 packets transmitted, 0 received", returncode=1
            )
        }
    )
    before = validate_topology(graph, runner=runner, platform_token="linux")
    after = validate_topology(refined, runner=runner, platform_token="linux")
    kinds_before = {item["kind"] for item in before.discrepancies}
    kinds_after = {item["kind"] for item in after.discrepancies}
    assert {"gateway_missing", "reachability_failed"} <= kinds_before
    assert kinds_after == kinds_before
    assert after.reachability == before.reachability


def test_unreachable_endpoint_falls_back_to_rules(topology, monkeypatch):
    monkeypatch.setenv("TRACETOPT_LLM_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("TRACETOPT_LLM_TIMEOUT", "1")

    def offline(request, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("tracetopt.refine.urllib.request.urlopen", offline)
    refined = refine_topology(topology)
    meta = refined["refinement_meta"]
    assert meta["llm_endpoint_configured"] is True
    assert meta["mode"] == "rules-fallback"
    assert any("LLM endpoint unavailable" in w for w in meta["warnings"])
    assert refined["source"] == topology["source"]
    assert validate_topology_schema(refined) == []


def test_key_list_from_env_is_parsed_for_rotation(monkeypatch):
    monkeypatch.setenv("TRACETOPT_LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("TRACETOPT_LLM_API_KEYS", "one, two ,,three")
    client = LlmClient.from_env()
    assert client is not None
    assert client.api_keys == ["one", "two", "three"]
    assert client.api_key == "one"


def test_provider_key_list_selects_endpoint(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEYS", "groq-one,groq-two")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    client = LlmClient.from_env()
    assert client is not None
    assert client.base_url == "https://api.groq.com/openai/v1"
    assert client.api_keys == ["groq-one", "groq-two"]
    assert client.model == "test-model"


def _response(content: str):
    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()
            return False

    return Response(content.encode("utf-8"))


def test_key_rotation_retries_rate_limited_key(monkeypatch):
    seen = []

    def fake_urlopen(request, timeout=None):
        auth = request.headers.get("Authorization")
        seen.append(auth)
        if auth == "Bearer one":
            raise urllib.error.HTTPError(request.full_url, 429, "rate limit", {}, None)
        return _response(
            '{"choices": [{"message": {"content": "{\\"nodes\\": {}}"}}]}'
        )

    monkeypatch.setattr("tracetopt.refine.urllib.request.urlopen", fake_urlopen)
    client = LlmClient(
        base_url="https://example.test/v1", model="m", api_keys=["one", "two"]
    )
    result = client.propose({"nodes": []})
    assert result == {"nodes": {}}
    assert seen == ["Bearer one", "Bearer two"]
    assert client.rotation_index == 0  # next call starts back at the first key


def test_all_keys_exhausted_falls_back_to_rules(topology, monkeypatch):
    def fake_urlopen(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 401, "unauthorized", {}, None)

    monkeypatch.setattr("tracetopt.refine.urllib.request.urlopen", fake_urlopen)
    client = LlmClient(base_url="https://example.test/v1", api_keys=["bad-one", "bad-two"])
    refined = refine_topology(topology, client=client)
    meta = refined["refinement_meta"]
    assert meta["mode"] == "rules-fallback"
    assert any("all API keys exhausted" in w for w in meta["warnings"])
    assert validate_topology_schema(refined) == []


def test_raw_telemetry_block_is_preserved(topology):
    graph = json.loads(json.dumps(topology))
    graph["raw_telemetry"] = {"interfaces": ["eth0"], "routes": ["default"]}
    refined = refine_topology(graph, llm_enabled=False)
    assert refined["raw_telemetry"] == graph["raw_telemetry"]
    assert refined["source"] == graph["source"]


def test_llm_mode_preserves_confidence_values(topology):
    target = next(n for n in topology["nodes"] if node_needs_refinement(n))
    proposal = {
        "nodes": {
            target["id"]: {
                "pt_model": "Server-PT",
                "ios_comment": "! REVIEW: confirm the device before applying",
            }
        },
        "links": {},
        "positions": {},
    }
    refined = refine_topology(topology, client=FakeClient(proposal))
    assert refined["refinement_meta"]["mode"] == "llm"
    assert refined["source"] == topology["source"]
    for original, updated in zip(topology["nodes"], refined["nodes"]):
        assert updated["confidence"] == original["confidence"]
    for original, updated in zip(topology["links"], refined["links"]):
        assert updated["confidence"] == original["confidence"]


def test_sample_fixture_refines_offline():
    root = Path(__file__).resolve().parents[1]
    graph = json.loads((root / "examples" / "sample_topology.json").read_text(encoding="utf-8"))
    refined = refine_topology(graph, llm_enabled=False)
    assert validate_topology_schema(refined) == []
    assert refined["source"] == graph["source"]
    assert refined["refinement_meta"]["raw_topology_sha256"] == raw_fingerprint(graph)
    targets = set(refined["refinement_meta"]["targets"]["nodes"])
    assert "node_ip_203_0_113_1" in targets
    hop = next(n for n in refined["nodes"] if n["id"] == "node_ip_203_0_113_1")
    assert {"pt_model", "ios_comment", "canvas_position"} <= set(hop["inferred"])
    assert hop["confidence"] == next(
        n["confidence"] for n in graph["nodes"] if n["id"] == "node_ip_203_0_113_1"
    )


def test_gateway_present_but_unreachable_is_reported_after_refinement():
    graph = _gateway_reachability_graph()
    graph["nodes"].append(
        {
            "id": "node_gw",
            "label": "gateway",
            "role": "gateway",
            "addresses": ["192.0.2.1"],
            "mac": None,
            "evidence": ["route:default"],
            "vendor_hint": {},
            "confidence": {"score": 0.90, "level": "high", "reasons": []},
            "pt_mapping": {
                "device_type": "router",
                "pt_model": "2911",
                "interface_hint": "GigabitEthernet0/0",
                "role": "gateway",
            },
        }
    )
    refined = refine_topology(graph, llm_enabled=False)
    runner = FakeRunner(
        {
            "ping -c 1 -W 1 192.0.2.1": CommandResult(stdout="0 received", returncode=1),
            "ping -c 1 -W 1 192.0.2.20": CommandResult(stdout="0 received", returncode=1),
        }
    )
    before = validate_topology(graph, runner=runner, platform_token="linux")
    after = validate_topology(refined, runner=runner, platform_token="linux")
    kinds_before = {item["kind"] for item in before.discrepancies}
    assert kinds_before == {"reachability_failed"}
    assert "gateway_missing" not in kinds_before
    assert {item["kind"] for item in after.discrepancies} == kinds_before
    assert after.reachability == before.reachability
