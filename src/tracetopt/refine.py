"""Optional AI/rule refinement of TraceToPT topologies.

The refinement stage never rewrites raw telemetry.  It deep-copies the input
topology and adds an ``inferred`` block per targeted node/link, where every
proposal records its value, source (``rules`` or ``llm``), confidence and
rationale.  Original ``source``, ``evidence``, ``addresses``, ``mac``,
``confidence`` and ``pt_mapping`` fields are left byte-for-byte intact.

An OpenAI-compatible endpoint is optional.  It is configured with environment
variables.  ``TRACETOPT_*`` wins, then ``OPENAI_*``, then a provider-specific
variable.  A provider key alone selects that provider's OpenAI-compatible
base URL; set its ``*_MODEL`` variable to a model your account can use.

==============================  =========================================
Variable                         Meaning
==============================  =========================================
TRACETOPT_LLM_BASE_URL           e.g. ``http://localhost:11434/v1`` (Ollama)
TRACETOPT_LLM_API_KEY            optional key for hosted/free-tier APIs
TRACETOPT_LLM_MODEL              default ``llama3.2``
TRACETOPT_LLM_TIMEOUT            seconds, default ``20``
TRACETOPT_LLM_API_KEYS           comma-separated keys, rotated in order
OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL
                                 recognised aliases
OPENROUTER_API_KEY / OPENROUTER_MODEL
                                 OpenRouter free and paid models
GEMINI_API_KEY / GOOGLE_API_KEY / GEMINI_MODEL
                                 Gemini OpenAI-compatibility endpoint
GROQ_API_KEY / GROQ_MODEL        Groq
CEREBRAS_API_KEY / CEREBRAS_MODEL
                                 Cerebras
==============================  =========================================

Each provider also accepts ``<PROVIDER>_BASE_URL`` and ``<PROVIDER>_API_KEYS``
as overrides.  Keys are tried in round-robin order across calls; a 401, 403,
or 429 response moves to the next key.  If no endpoint is configured, all keys
fail, or the response is unusable, the module falls back to deterministic
rules.  Refinement cannot break an offline pipeline.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

from .topology import SCHEMA_VERSION, validate_topology_schema

GRID = 20
DEFAULT_MODEL = "llama3.2"
DEFAULT_TIMEOUT = 20.0

ALLOWED_PT_MODELS = ("2911", "2960-24TT", "PC-PT", "Server-PT", "Cloud-PT", "Router-PT")
ALLOWED_CABLE_TYPES = (
    "Copper Straight-Through",
    "Copper Crossover",
    "Serial DCE",
    "Fiber",
    "Logical L3 (no physical cable)",
)

_ENV_KEYS = {
    "base_url": (
        "TRACETOPT_LLM_BASE_URL",
        "OPENAI_BASE_URL",
        "OPENROUTER_BASE_URL",
        "GEMINI_BASE_URL",
        "GOOGLE_BASE_URL",
        "GROQ_BASE_URL",
        "CEREBRAS_BASE_URL",
    ),
    "api_key": (
        "TRACETOPT_LLM_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "CEREBRAS_API_KEY",
    ),
    "api_key_list": (
        "TRACETOPT_LLM_API_KEYS",
        "OPENAI_API_KEYS",
        "OPENROUTER_API_KEYS",
        "GEMINI_API_KEYS",
        "GOOGLE_API_KEYS",
        "GROQ_API_KEYS",
        "CEREBRAS_API_KEYS",
    ),
    "model": (
        "TRACETOPT_LLM_MODEL",
        "OPENAI_MODEL",
        "OPENROUTER_MODEL",
        "GEMINI_MODEL",
        "GOOGLE_MODEL",
        "GROQ_MODEL",
        "CEREBRAS_MODEL",
    ),
    "timeout": ("TRACETOPT_LLM_TIMEOUT",),
}

# Provider key variable -> (base URL, model variable, key-list variable).
_PROVIDER_PRESETS = {
    "OPENROUTER_API_KEY": ("https://openrouter.ai/api/v1", "OPENROUTER_MODEL", "OPENROUTER_API_KEYS"),
    "GEMINI_API_KEY": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_MODEL",
        "GEMINI_API_KEYS",
    ),
    "GOOGLE_API_KEY": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GOOGLE_MODEL",
        "GOOGLE_API_KEYS",
    ),
    "GROQ_API_KEY": ("https://api.groq.com/openai/v1", "GROQ_MODEL", "GROQ_API_KEYS"),
    "CEREBRAS_API_KEY": ("https://api.cerebras.ai/v1", "CEREBRAS_MODEL", "CEREBRAS_API_KEYS"),
}


class RefinementError(RuntimeError):
    """Raised for unusable LLM responses; callers fall back to rules."""


class RefinementClient(Protocol):
    """Minimal interface so tests can inject a fake client."""

    available: bool

    def propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        ...


_SYSTEM_PROMPT = """You refine network topology hypotheses for Cisco Packet Tracer labs.
Return ONLY a JSON object with this exact shape:
{"nodes":{"<node_id>":{"pt_model":"<allowed model>","ios_comment":"<short comment>"}},
 "links":{"<link_id>":{"cable_type":"<allowed cable type>"}},
 "positions":{"<node_id>":{"x":<integer>,"y":<integer>,"tier":<0-3>}}}
Rules: use only the supplied node/link ids; choose pt_model and cable_type from the
provided allowed lists; snap x and y to multiples of 20; never invent addresses,
MACs or telemetry; keep comments short and mark uncertainty with REVIEW or VERIFY.
Do not include explanations outside the JSON object."""


def _first_env(*keys: str) -> str | None:
    for key in keys:
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    return None


def _split_keys(raw: str | None) -> list[str]:
    """Parse a comma-separated key list from an environment variable."""

    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from a model response, tolerating code fences."""

    if not isinstance(text, str) or not text.strip():
        raise RefinementError("empty LLM response")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1] if cleaned.count("```") >= 2 else cleaned[3:]
        if cleaned.lstrip().startswith("json"):
            cleaned = cleaned.lstrip()[4:]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise RefinementError("LLM response contained no JSON object")
    try:
        payload = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise RefinementError(f"LLM response was not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise RefinementError("LLM response was not a JSON object")
    return payload


@dataclass
class LlmClient:
    """OpenAI-compatible chat-completions client using only the stdlib."""

    base_url: str
    model: str = DEFAULT_MODEL
    api_key: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    api_keys: list[str] = field(default_factory=list)
    rotation_index: int = 0

    def __post_init__(self) -> None:
        if not self.api_keys and self.api_key:
            self.api_keys = [self.api_key]
        if self.api_keys and not self.api_key:
            self.api_key = self.api_keys[0]

    @property
    def available(self) -> bool:
        return bool(self.base_url.strip())

    def _ordered_keys(self) -> list[str | None]:
        if not self.api_keys:
            return [None]
        start = self.rotation_index % len(self.api_keys)
        return self.api_keys[start:] + self.api_keys[:start]

    @classmethod
    def from_env(cls) -> "LlmClient | None":
        base_url = _first_env(*_ENV_KEYS["base_url"])
        if not base_url:
            # A provider key, or a list of keys, selects its compatible URL.
            for key, (preset_url, _model_key, keys_env) in _PROVIDER_PRESETS.items():
                if _first_env(key) or _first_env(keys_env):
                    base_url = preset_url
                    break
        if not base_url:
            return None
        timeout_raw = _first_env(*_ENV_KEYS["timeout"])
        try:
            timeout = float(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT
        except ValueError:
            timeout = DEFAULT_TIMEOUT
        keys = _split_keys(_first_env(*_ENV_KEYS["api_key_list"]))
        api_key = _first_env(*_ENV_KEYS["api_key"])
        return cls(
            base_url=base_url,
            model=_first_env(*_ENV_KEYS["model"]) or DEFAULT_MODEL,
            api_key=api_key or (keys[0] if keys else None),
            api_keys=keys,
            timeout=max(1.0, timeout),
        )

    def propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = self.base_url.rstrip("/") + "/chat/completions"
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload, sort_keys=True)},
            ],
            "temperature": 0.1,
        }

        def request(key: str | None, with_response_format: bool) -> str:
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            request_body = dict(body)
            if with_response_format:
                request_body["response_format"] = {"type": "json_object"}
            req = urllib.request.Request(  # noqa: S310 - URL comes from explicit env config
                url,
                data=json.dumps(request_body).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", "replace")
            data = json.loads(raw)
            try:
                return str(data["choices"][0]["message"]["content"])
            except (KeyError, IndexError, TypeError) as exc:
                raise RefinementError(f"unexpected chat-completions response: {exc}") from exc

        ordered = self._ordered_keys()
        start = self.rotation_index % len(ordered) if self.api_keys else 0
        last_status: int | None = None

        for offset, key in enumerate(ordered):
            try:
                content = request(key, True)
            except urllib.error.HTTPError as exc:
                if exc.code in (400, 404, 422):
                    # Some local servers reject response_format; retry without it.
                    try:
                        content = request(key, False)
                    except urllib.error.HTTPError as retry_exc:
                        if retry_exc.code in (401, 403, 429):
                            last_status = retry_exc.code
                            continue
                        raise RefinementError(
                            f"LLM endpoint returned HTTP {retry_exc.code}"
                        ) from retry_exc
                    except RefinementError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        raise RefinementError(f"LLM endpoint unavailable: {exc}") from exc
                elif exc.code in (401, 403, 429):
                    last_status = exc.code
                    continue
                else:
                    raise RefinementError(f"LLM endpoint returned HTTP {exc.code}") from exc
            except RefinementError:
                raise
            except Exception as exc:  # noqa: BLE001 - offline safety: never propagate
                raise RefinementError(f"LLM endpoint unavailable: {exc}") from exc

            if self.api_keys:
                self.rotation_index = (start + offset + 1) % len(self.api_keys)
            return _parse_json_object(content)

        raise RefinementError(f"all API keys exhausted (last HTTP {last_status})")


def raw_fingerprint(topology: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical input document, for telemetry-integrity checks."""

    canonical = json.dumps(topology, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _confidence_score(item: Mapping[str, Any]) -> float:
    value = (item.get("confidence") or {}).get("score", 1.0)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 1.0


def node_needs_refinement(node: Mapping[str, Any]) -> bool:
    """Select low-confidence or ambiguous nodes."""

    score = _confidence_score(node)
    role = node.get("role")
    pt = node.get("pt_mapping") or {}
    vendor = (node.get("vendor_hint") or {}).get("vendor")
    if score < 0.85:
        return True
    if pt.get("device_type") in {None, "unknown"}:
        return True
    if role in {"l3_hop", "route_next_hop", "l2_neighbor"}:
        return True
    if not vendor:
        return True
    return False


def link_needs_refinement(link: Mapping[str, Any]) -> bool:
    """Select low-confidence or ambiguous links."""

    if _confidence_score(link) < 0.85:
        return True
    if link.get("type") in {None, "unknown", "l3"}:
        return True
    evidence = " ".join(str(e) for e in link.get("evidence") or [])
    return "traceroute" in evidence.lower()


def _snap(value: float) -> int:
    return int(round(value / GRID) * GRID)


def _tier_for_role(role: str | None) -> int:
    return {
        "gateway": 0,
        "host": 1,
        "l2_neighbor": 1,
        "route_next_hop": 2,
        "l3_hop": 3,
    }.get(role or "", 2)


def rules_layout(topology: Mapping[str, Any], node_ids: set[str]) -> dict[str, dict[str, int]]:
    """Deterministic tiered layout that keeps nodes separated on a 20px grid."""

    groups: dict[int, list[str]] = {}
    for node in topology.get("nodes", []):
        if node.get("id") not in node_ids:
            continue
        groups.setdefault(_tier_for_role(node.get("role")), []).append(str(node.get("id")))
    positions: dict[str, dict[str, int]] = {}
    for tier, ids in sorted(groups.items()):
        ids.sort()
        count = len(ids)
        for index, node_id in enumerate(ids):
            x = _snap(600 + (index - (count - 1) / 2) * 260)
            positions[node_id] = {"x": x, "y": _snap(120 + tier * 160), "tier": tier}
    return positions


def rules_for_node(node: Mapping[str, Any]) -> dict[str, Any]:
    """Deterministic pt_model and IOS comment proposal for one node."""

    role = node.get("role")
    score = _confidence_score(node)
    vendor = (node.get("vendor_hint") or {}).get("vendor")
    role_hint = (node.get("vendor_hint") or {}).get("role_hint")
    reasons: list[str] = []

    if role == "gateway":
        model, reason = "2911", "gateway role implies a layer-3 device"
    elif role == "host":
        model, reason = "PC-PT", "local host is modelled as an end device"
    elif role in {"l3_hop", "route_next_hop"}:
        model, reason = "2911", "next-hop/traceroute role implies a router"
    elif role == "l2_neighbor":
        if role_hint in {"server", "virtual-machine"}:
            model, reason = "Server-PT", f"OUI role hint '{role_hint}' suggests a server"
        elif role_hint == "endpoint":
            model, reason = "PC-PT", f"OUI role hint '{role_hint}' suggests an endpoint"
        elif role_hint == "network-equipment":
            model, reason = "2960-24TT", "OUI suggests network equipment on an L2 link"
        else:
            model, reason = "2960-24TT", "ambiguous L2 neighbour; switch is a neutral placeholder"
    else:
        model, reason = "2911", "ambiguous role; router is a conservative placeholder"
    reasons.append(reason)

    comments: list[str] = []
    if score < 0.60:
        comments.append(
            "! REVIEW: low-confidence inference (" + f"{score:.2f}" + "); verify with CDP/LLDP or a physical trace"
        )
    if role in {"l3_hop", "route_next_hop"}:
        comments.append("! REVIEW: hop identity was inferred, not inventoried; confirm the device and interface")
    if not vendor:
        comments.append("! REVIEW: no OUI vendor matched; device model is a placeholder")
    if role == "gateway" and score >= 0.90:
        comments.append("! VERIFY: gateway derived from a default route; confirm interface and addressing")
    if not comments:
        comments.append("! VERIFY: starter configuration; review addresses and interface numbers")

    return {
        "pt_model": {
            "value": model,
            "source": "rules",
            "confidence": round(min(0.85, max(0.35, score)), 2),
            "rationale": reasons,
        },
        "ios_comment": {
            "value": "\n".join(comments),
            "source": "rules",
            "confidence": round(min(0.85, max(0.35, score)), 2),
            "rationale": ["generated from confidence level, role and OUI evidence"],
        },
    }


def rules_for_link(
    topology: Mapping[str, Any], link: Mapping[str, Any]
) -> dict[str, Any]:
    """Deterministic Packet Tracer cable choice for one link."""

    by_id = {n.get("id"): n for n in topology.get("nodes", [])}
    source = by_id.get(link.get("source")) or {}
    target = by_id.get(link.get("target")) or {}
    source_type = (source.get("pt_mapping") or {}).get("device_type")
    target_type = (target.get("pt_mapping") or {}).get("device_type")
    score = _confidence_score(link)
    rationale: list[str] = []

    if link.get("type") == "ethernet":
        if source_type == target_type and source_type in {"pc", "server", "switch"}:
            cable = "Copper Crossover"
            rationale.append("Packet Tracer often needs crossover between like device classes")
        else:
            cable = "Copper Straight-Through"
            rationale.append("observed ARP link between different device classes")
    elif source_type == "router" and target_type == "router":
        cable = "Serial DCE"
        rationale.append("router-to-router L3 path; set clock rate on the DCE end in Packet Tracer")
    else:
        cable = "Logical L3 (no physical cable)"
        rationale.append("traceroute-only path; no physical cable was observed")

    if score < 0.60:
        rationale.append("low link confidence; verify cabling before building it")
    return {
        "cable_type": {
            "value": cable,
            "source": "rules",
            "confidence": round(min(0.85, max(0.30, score)), 2),
            "rationale": rationale,
        }
    }


def _parse_position(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    try:
        x, y, tier = int(raw["x"]), int(raw["y"]), int(raw["tier"])
    except (KeyError, TypeError, ValueError):
        return None
    if not 0 <= tier <= 3:
        return None
    return {"x": _snap(x), "y": _snap(y), "tier": tier}


def _model_suggestion(raw: Any, field: str, allowed: tuple[str, ...]) -> tuple[Any, str] | None:
    if not isinstance(raw, dict):
        return None
    value = raw.get(field)
    if isinstance(value, str):
        value = value.strip()
        if value and (not allowed or value in allowed):
            return value, ""
    if field == "ios_comment" and isinstance(value, str) and value.strip():
        return value.strip(), ""
    if field == "position":
        parsed = _parse_position(raw)  # the LLM supplies {x, y, tier} directly
        return (parsed, "") if parsed else None
    return None


def _validation_error(message: str) -> dict[str, Any]:
    return {"valid": False, "errors": [message], "proposals": 0, "applied": []}


def validate_refinement_proposal(proposal: Mapping[str, Any], topology: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an LLM proposal without trusting it to know the graph."""

    if not isinstance(proposal, dict):
        return _validation_error("proposal must be a JSON object")
    node_ids = {n.get("id") for n in topology.get("nodes", [])}
    link_ids = {l.get("id") for l in topology.get("links", [])}
    errors: list[str] = []
    applied: list[str] = []
    count = 0

    for section, allowed_ids, allowed_values, fields in (
        ("nodes", node_ids, ALLOWED_PT_MODELS, ("pt_model", "ios_comment")),
        ("links", link_ids, ALLOWED_CABLE_TYPES, ("cable_type",)),
    ):
        entries = proposal.get(section) or {}
        if not isinstance(entries, dict):
            errors.append(f"'{section}' must be an object")
            continue
        for key, value in entries.items():
            if key not in allowed_ids:
                errors.append(f"unknown {section[:-1]} id: {key}")
                continue
            for field_name in fields:
                parsed = _model_suggestion(value, field_name, allowed_values)
                if parsed is None:
                    errors.append(f"invalid {field_name} for {key}")
                    continue
                applied.append(f"{section}.{key}.{field_name}")
                count += 1

    positions = proposal.get("positions") or {}
    if not isinstance(positions, dict):
        errors.append("'positions' must be an object")
    else:
        for key, value in positions.items():
            if key not in node_ids:
                errors.append(f"unknown node id in positions: {key}")
                continue
            parsed = _parse_position(value)
            if parsed is None:
                errors.append(f"invalid position for {key}")
                continue
            applied.append(f"positions.{key}")
            count += 1

    return {"valid": count > 0, "errors": errors[:10], "proposals": count, "applied": applied}


def _apply_llm_proposals(
    refined: dict[str, Any],
    proposal: Mapping[str, Any],
    validation: Mapping[str, Any],
    model: str,
) -> int:
    applied = 0
    nodes = {n["id"]: n for n in refined.get("nodes", [])}
    links = {l["id"]: l for l in refined.get("links", [])}

    for key in validation.get("applied", []):
        parts = key.split(".")
        section, item_id, field_name = parts[0], parts[1], parts[2] if len(parts) > 2 else ""
        target = nodes.get(item_id) if section == "nodes" else links.get(item_id) if section == "links" else nodes.get(item_id)
        if target is None:
            continue
        inferred = target.setdefault("inferred", {})
        if section == "nodes":
            raw = (proposal.get("nodes") or {}).get(item_id) or {}
            if field_name == "pt_model":
                value = str(raw.get("pt_model", "")).strip()
                if value in ALLOWED_PT_MODELS:
                    inferred["pt_model"] = {
                        "value": value,
                        "source": "llm",
                        "confidence": 0.70,
                        "rationale": [f"proposed by {model}", "verify before applying"],
                    }
                    applied += 1
            elif field_name == "ios_comment":
                value = str(raw.get("ios_comment", "")).strip()
                if value:
                    inferred["ios_comment"] = {
                        "value": value,
                        "source": "llm",
                        "confidence": 0.60,
                        "rationale": [f"proposed by {model}", "comment only; no config was changed"],
                    }
                    applied += 1
        elif section == "links":
            raw = (proposal.get("links") or {}).get(item_id) or {}
            value = str(raw.get("cable_type", "")).strip()
            if value in ALLOWED_CABLE_TYPES:
                inferred["cable_type"] = {
                    "value": value,
                    "source": "llm",
                    "confidence": 0.65,
                    "rationale": [f"proposed by {model}", "no physical cable was observed"],
                }
                applied += 1
        else:  # positions
            raw = (proposal.get("positions") or {}).get(item_id) or {}
            parsed = _parse_position(raw)
            if parsed:
                inferred["canvas_position"] = {
                    "value": parsed,
                    "source": "llm",
                    "confidence": 0.60,
                    "rationale": [f"proposed by {model}", "schematic tier layout, not physical placement"],
                }
                applied += 1
    return applied


def refine_topology(
    topology: Mapping[str, Any],
    client: RefinementClient | None = None,
    llm_enabled: bool = True,
) -> dict[str, Any]:
    """Return a refined copy of ``topology`` with explicit inferred fields.

    ``client`` is injectable for deterministic tests.  When ``llm_enabled`` is
    false, or no client is configured, deterministic rules are used.  Any LLM
    failure is caught and converted into a rules fallback.
    """

    source_client = client if client is not None else (LlmClient.from_env() if llm_enabled else None)
    warnings: list[str] = []
    mode = "rules"
    model = getattr(source_client, "model", "")
    llm_applied = 0
    validation: dict[str, Any] | None = None

    refined = copy.deepcopy(dict(topology))
    target_nodes = [n for n in refined.get("nodes", []) if node_needs_refinement(n)]
    target_links = [l for l in refined.get("links", []) if link_needs_refinement(l)]
    target_ids = {str(n.get("id")) for n in target_nodes}
    layout = rules_layout(refined, target_ids)

    # Rules always provide a complete, safe baseline.
    for node in target_nodes:
        node["inferred"] = rules_for_node(node)
        position = layout.get(str(node.get("id")))
        if position:
            node["inferred"]["canvas_position"] = {
                "value": position,
                "source": "rules",
                "confidence": 0.75,
                "rationale": ["tier layout grouped by role", "schematic, not physical placement"],
            }
    for link in target_links:
        link["inferred"] = rules_for_link(refined, link)

    if source_client is not None and getattr(source_client, "available", False):
        payload = {
            "task": "refine topology hypotheses for Cisco Packet Tracer",
            "allowed_pt_models": list(ALLOWED_PT_MODELS),
            "allowed_cable_types": list(ALLOWED_CABLE_TYPES),
            "grid_px": GRID,
            "nodes": [
                {
                    "id": n.get("id"),
                    "label": n.get("label"),
                    "role": n.get("role"),
                    "confidence": (n.get("confidence") or {}).get("score"),
                    "vendor_hint": n.get("vendor_hint"),
                    "evidence": n.get("evidence"),
                }
                for n in target_nodes
            ],
            "links": [
                {
                    "id": l.get("id"),
                    "type": l.get("type"),
                    "source": l.get("source"),
                    "target": l.get("target"),
                    "confidence": (l.get("confidence") or {}).get("score"),
                    "evidence": l.get("evidence"),
                }
                for l in target_links
            ],
            "target_node_ids": sorted(target_ids),
            "baseline_rule_layout": layout,
        }
        try:
            proposal = source_client.propose(payload)
            validation = validate_refinement_proposal(proposal, refined)
            if not validation["valid"]:
                raise RefinementError("no usable LLM proposals: " + "; ".join(validation["errors"] or ["empty"]))
            llm_applied = _apply_llm_proposals(refined, proposal, validation, model or "llm")
            if llm_applied:
                mode = "llm"
            else:
                mode = "rules-fallback"
                warnings.append("LLM response had no usable proposals; deterministic rules retained")
        except RefinementError as exc:
            mode = "rules-fallback"
            warnings.append(f"LLM refinement unavailable, used rules: {exc}")
        except Exception as exc:  # noqa: BLE001 - endpoint faults must not break the pipeline
            mode = "rules-fallback"
            warnings.append(f"LLM refinement failed, used rules: {type(exc).__name__}: {exc}")
    else:
        warnings.append("No LLM endpoint configured; deterministic rules used")

    refined["refinement_meta"] = {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "llm_endpoint_configured": bool(
            source_client is not None and getattr(source_client, "available", False)
        ),
        "model": model or None,
        "targets": {
            "nodes": sorted(target_ids),
            "links": sorted(str(l.get("id")) for l in target_links),
        },
        "proposal_count": sum(
            1
            for item in list(target_nodes) + list(target_links)
            for _ in (item.get("inferred") or {})
        ),
        "llm_proposals_applied": llm_applied,
        "llm_validation": validation,
        "raw_topology_sha256": raw_fingerprint(topology),
        "warnings": warnings,
        "note": (
            "All values under 'inferred' are proposals, not telemetry. Raw source and "
            "original node/link fields are preserved unchanged. Schematic positions "
            "do not represent physical placement."
        ),
    }
    return refined


def render_refinement_report(refined: Mapping[str, Any]) -> str:
    """Render a short Markdown summary of the refinement proposals."""

    meta = refined.get("refinement_meta") or {}
    lines = [
        "# TraceToPT refinement report",
        "",
        f"- Mode: **{meta.get('mode', 'rules')}**",
        f"- Model: `{meta.get('model') or 'none'}`",
        f"- LLM proposals applied: **{meta.get('llm_proposals_applied', 0)}**",
        f"- Raw topology SHA-256: `{meta.get('raw_topology_sha256', '')}`",
        "",
        "All values listed below are inferred proposals. Raw telemetry and original "
        "topology fields were preserved.",
        "",
        "## Nodes",
        "",
    ]
    for node in refined.get("nodes", []):
        inferred = node.get("inferred") or {}
        if not inferred:
            continue
        lines.append(f"### {node.get('label', node.get('id'))}")
        for field, proposal in inferred.items():
            value = proposal.get("value")
            if isinstance(value, dict):
                value = f"x={value.get('x')}, y={value.get('y')}, tier={value.get('tier')}"
            lines.append(
                f"- `{field}` = {value} "
                f"(source: {proposal.get('source')}, confidence: {proposal.get('confidence')})"
            )
        lines.append("")
    lines.extend(["## Links", ""])
    for link in refined.get("links", []):
        inferred = link.get("inferred") or {}
        if not inferred:
            continue
        cable = inferred.get("cable_type") or {}
        lines.append(
            f"- `{link.get('id')}`: {cable.get('value')} "
            f"(source: {cable.get('source')}, confidence: {cable.get('confidence')})"
        )
    lines.append("")
    if meta.get("warnings"):
        lines.extend(["## Warnings", ""])
        lines.extend(f"- {warning}" for warning in meta["warnings"])
        lines.append("")
    return "\n".join(lines)


__all__ = [
    "ALLOWED_CABLE_TYPES",
    "ALLOWED_PT_MODELS",
    "GRID",
    "LlmClient",
    "RefinementClient",
    "RefinementError",
    "link_needs_refinement",
    "node_needs_refinement",
    "raw_fingerprint",
    "refine_topology",
    "render_refinement_report",
    "rules_for_link",
    "rules_for_node",
    "rules_layout",
    "validate_refinement_proposal",
]
