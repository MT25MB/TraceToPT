from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from tests.conftest import (
    IP_ADDR,
    IP_NEIGH,
    IP_ROUTE,
    TRACE_EXTERNAL,
    TRACE_GATEWAY,
    FakeRunner,
)
from tracetopt.cli import main
from tracetopt.discovery.runner import CommandResult
from tracetopt.exporters import (
    ExporterNotFound,
    ExportError,
    available_exporters,
    get_exporter,
    load_exporters,
    register,
    run_exporters,
    unregister,
)
from tracetopt.exporters.base import ExportResult, validate_topology_for_export
from tracetopt.io_utils import read_json, write_json
from tracetopt.packet_tracer import build_wiring_manifest
from tracetopt.topology import validate_topology_schema


def test_registry_contains_builtin_adapters():
    names = available_exporters()
    assert names == ["ios-bundle", "json-bundle", "manifest"]
    for name in names:
        exporter = get_exporter(name)
        assert exporter.name == name
        assert exporter.description
        assert exporter.output_extensions
        assert exporter.output_patterns
        assert callable(exporter.export)


def test_custom_exporter_registers_and_runs_with_builtins(topology, tmp_path):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "custom_exporter_example", root / "examples" / "custom_exporter.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    adapter = module.MarkdownSummaryExporter()

    register(adapter)
    try:
        assert get_exporter("markdown-summary") is adapter
        context = dict(topology)
        context["_validation"] = {"checks": [], "discrepancies": []}
        results = run_exporters(
            ["markdown-summary", "json-bundle", "ios-bundle", "manifest"],
            context,
            tmp_path,
        )
    finally:
        unregister("markdown-summary")

    assert [result.exporter for result in results] == [
        "markdown-summary",
        "json-bundle",
        "ios-bundle",
        "manifest",
    ]
    assert all(not result.skipped for result in results)
    summary = (tmp_path / "topology_summary.md").read_text(encoding="utf-8")
    assert summary.startswith("# Topology summary")
    assert "Nodes:" in summary
    assert (tmp_path / "pt_wiring_manifest.json").exists()
    assert (tmp_path / "topology_report.md").exists()


def test_unknown_exporter_reports_available_names():
    with pytest.raises(ExporterNotFound) as exc:
        get_exporter("does-not-exist")
    assert "available:" in str(exc.value)
    assert "manifest" in str(exc.value)


def test_load_exporters_collects_errors_instead_of_raising():
    adapters, errors = load_exporters(["manifest", "does-not-exist"])
    assert [adapter.name for adapter in adapters] == ["manifest"]
    assert len(errors) == 1
    assert "unknown exporter" in str(errors[0])


def test_manifest_exporter_writes_planning_files(topology, tmp_path):
    result = get_exporter("manifest").export(topology, tmp_path)
    assert isinstance(result, ExportResult)
    assert not result.skipped
    written = {path.name for path in result.files}
    assert written == {"pt_wiring_manifest.json", "pt_script_commands.txt"}
    assert read_json(tmp_path / "pt_wiring_manifest.json")["devices"]
    assert "STEP 1: DEVICES AND PLACEMENT" in (
        tmp_path / "pt_script_commands.txt"
    ).read_text(encoding="utf-8")


def test_ios_bundle_exporter_writes_report_and_configs(topology, tmp_path):
    result = get_exporter("ios-bundle").export(topology, tmp_path)
    assert not result.skipped
    assert (tmp_path / "topology_report.md").exists()
    configs = list((tmp_path / "ios_configs").glob("*.ios"))
    assert len(configs) == len(topology["nodes"])
    assert (tmp_path / "ios_configs" / "ios_bundle.txt").exists()


def test_json_bundle_without_validation_writes_topology_only(topology, tmp_path):
    result = get_exporter("json-bundle").export(topology, tmp_path)
    assert not result.skipped
    assert [path.name for path in result.files] == ["topology.json"]
    assert (tmp_path / "topology.json").exists()
    assert not (tmp_path / "validation.json").exists()
    assert "validation.json skipped" in (result.reason or "")


def test_cli_export_without_validation_still_writes_topology(tmp_path, capsys):
    root = Path(__file__).resolve().parents[1]
    topology_path = root / "examples" / "topology.example.json"
    out_dir = tmp_path / "out"
    assert main(
        [
            "export",
            "--topology",
            str(topology_path),
            "--out-dir",
            str(out_dir),
            "--exporters",
            "json-bundle",
        ]
    ) == 0
    assert read_json(out_dir / "topology.json")["nodes"]
    assert not (out_dir / "validation.json").exists()
    assert "validation.json skipped" in capsys.readouterr().out


def test_json_bundle_writes_normalized_json(topology, tmp_path):
    context = dict(topology)
    context["_validation"] = {"checks": [], "discrepancies": []}
    context["_coordinates"] = {"node_local": {"x": 20, "y": 20}}
    result = get_exporter("json-bundle").export(context, tmp_path)
    assert not result.skipped
    written = read_json(tmp_path / "topology.json")
    assert "_validation" not in written
    assert "_coordinates" not in written
    assert validate_topology_schema(written) == []
    assert read_json(tmp_path / "validation.json") == context["_validation"]


def test_run_exporters_skips_unconfigured_adapter(topology, tmp_path):
    class OptionalAdapter:
        name = "pt-automation"
        description = "optional Packet Tracer automation"
        output_extensions = (".pt",)
        output_patterns = ("automation.pt",)

        def export(self, topology, out_dir):
            raise ExportError(
                "exporter 'pt-automation' is not configured",
                exporter=self.name,
                missing_dependency="PT_AUTOMATION_URL",
            )

    register(OptionalAdapter)
    try:
        assert "pt-automation" in available_exporters()
        results = run_exporters(["manifest", "pt-automation"], topology, tmp_path)
    finally:
        unregister("pt-automation")

    assert [result.exporter for result in results] == ["manifest", "pt-automation"]
    assert not results[0].skipped
    assert results[1].skipped
    assert "not configured" in (results[1].reason or "")
    assert (tmp_path / "pt_wiring_manifest.json").exists()


def test_sample_topology_is_exportable():
    root = Path(__file__).resolve().parents[1]
    for name in ("examples/sample_topology.json", "site/sample_topology.json"):
        data = json.loads((root / name).read_text(encoding="utf-8"))
        assert validate_topology_for_export(data) == []


def test_sample_topology_round_trips_coordinates_and_exports(tmp_path):
    root = Path(__file__).resolve().parents[1]
    sample = json.loads((root / "examples" / "sample_topology.json").read_text(encoding="utf-8"))
    site_copy = json.loads((root / "site" / "sample_topology.json").read_text(encoding="utf-8"))
    assert sample == site_copy
    assert validate_topology_schema(sample) == []
    assert validate_topology_for_export(sample) == []

    updated = copy.deepcopy(sample)
    for index, node in enumerate(updated["nodes"]):
        x = 40 + (index % 4) * 260
        y = 40 + (index // 4) * 140
        node["canvas_position"] = {"x": x, "y": y}

    path = write_json(tmp_path / "topology.json", updated)
    reloaded = read_json(path)
    assert validate_topology_schema(reloaded) == []
    assert validate_topology_for_export(reloaded) == []

    for original, node in zip(sample["nodes"], reloaded["nodes"]):
        for field in ("id", "label", "role", "addresses", "mac", "evidence",
                      "vendor_hint", "confidence", "pt_mapping"):
            assert node[field] == original[field]
        position = node["canvas_position"]
        assert position["x"] % 20 == 0 and position["y"] % 20 == 0

    validation = read_json(root / "examples" / "validation.example.json")
    context = dict(reloaded)
    context["_validation"] = validation
    out_dir = tmp_path / "exports"
    results = run_exporters(
        ["manifest", "ios-bundle", "json-bundle"], context, out_dir
    )
    assert all(not result.skipped for result in results)
    for name in (
        "pt_wiring_manifest.json",
        "pt_script_commands.txt",
        "validation.json",
        "topology_report.md",
    ):
        assert (out_dir / name).stat().st_size > 0


def test_sample_canvas_positions_reach_manifest_and_json_bundle(tmp_path):
    root = Path(__file__).resolve().parents[1]
    sample = json.loads((root / "examples" / "sample_topology.json").read_text(encoding="utf-8"))
    positions: dict[str, dict[str, int]] = {}
    for index, node in enumerate(sample["nodes"]):
        position = {"x": 100 + index * 20, "y": 200 + index * 20}
        node["canvas_position"] = position
        positions[str(node["id"])] = position

    context = dict(sample)
    context["_validation"] = {"checks": [], "discrepancies": []}
    context["_coordinates"] = positions

    manifest = build_wiring_manifest(context, coordinates=positions)
    assert manifest["layout"]["authoritative"] is True
    devices = {device["id"]: device for device in manifest["devices"]}
    for node_id, position in positions.items():
        assert devices[node_id]["position"]["x"] == position["x"]
        assert devices[node_id]["position"]["y"] == position["y"]

    results = run_exporters(["manifest", "json-bundle"], context, tmp_path)
    assert all(not result.skipped for result in results)
    written = read_json(tmp_path / "topology.json")
    assert "_coordinates" not in written
    for original, node in zip(sample["nodes"], written["nodes"]):
        assert node["canvas_position"] == original["canvas_position"]
    assert read_json(tmp_path / "pt_wiring_manifest.json")["devices"]


def test_site_and_web_bundles_reference_sample_topology():
    root = Path(__file__).resolve().parents[1]
    assert "sample_topology.json" in (root / "site" / "config.js").read_text(encoding="utf-8")
    assert (root / "site" / "sample_topology.json").exists()
    web = (root / "web" / "topology_viewer.html").read_text(encoding="utf-8")
    assert "topology.json" in web
    assert "Export coordinates" in web


@pytest.mark.parametrize("node_id", ["../escape", "a/b", "a\\b", "CON", "..", "n1:alt"])
def test_validation_rejects_unsafe_node_ids(node_id):
    topology = {
        "schema_version": "1.0",
        "nodes": [{"id": node_id, "addresses": []}],
        "links": [],
    }
    errors = validate_topology_for_export(topology)
    assert any("id" in error for error in errors), errors


def test_ios_bundle_rejects_path_traversal_node_id(tmp_path):
    topology = {
        "schema_version": "1.0",
        "nodes": [{"id": "../../escape", "addresses": ["192.0.2.10/24"]}],
        "links": [],
    }
    with pytest.raises(ExportError):
        get_exporter("ios-bundle").export(topology, tmp_path / "out")
    assert not list(tmp_path.rglob("*.ios"))
    assert not (tmp_path / "escape.ios").exists()


def test_validation_rejects_coordinates_for_unknown_nodes():
    topology = {
        "schema_version": "1.0",
        "nodes": [{"id": "n1"}],
        "links": [],
        "_coordinates": {"ghost": {"x": 20, "y": 20}},
    }
    errors = validate_topology_for_export(topology)
    assert any("_coordinates.ghost" in error for error in errors)


def test_validation_rejects_malformed_topology_before_writes(tmp_path):
    broken = {
        "schema_version": "1.0",
        "nodes": [
            {"id": "n1", "canvas_position": {"x": "left", "y": 20}},
            {"id": "n1", "confidence": {"score": 4}},
        ],
        "links": [{"source": "n1", "target": "missing"}],
    }
    with pytest.raises(Exception) as exc:
        run_exporters(["manifest", "json-bundle"], broken, tmp_path)
    message = str(exc.value)
    assert "canvas_position" in message
    assert "duplicate node id" in message
    assert "confidence.score" in message
    assert "target must reference" in message
    assert not list(tmp_path.iterdir())


def test_adapter_export_validates_topology_directly(tmp_path):
    broken = {"schema_version": "1.0", "nodes": [{"id": "n1"}], "links": []}
    broken["nodes"][0]["canvas_position"] = {"x": 10, "y": "up"}
    with pytest.raises(Exception) as exc:
        get_exporter("manifest").export(broken, tmp_path)
    assert "canvas_position" in str(exc.value)
    assert not list(tmp_path.iterdir())


def test_missing_optional_fields_are_tolerated(tmp_path):
    minimal = {
        "schema_version": "1.0",
        "nodes": [{"id": "n1", "addresses": ["192.0.2.10/24"]}],
        "links": [],
        "_validation": {},
    }
    results = run_exporters(
        ["manifest", "ios-bundle", "json-bundle"], minimal, tmp_path
    )
    assert all(not result.skipped for result in results)
    assert (tmp_path / "pt_wiring_manifest.json").exists()
    assert (tmp_path / "topology_report.md").exists()
    assert (tmp_path / "validation.json").exists()


def test_cli_export_malformed_topology_exits_nonzero(tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "nodes": [{"id": "n1", "canvas_position": {"x": 10, "y": "up"}}],
                "links": [],
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    assert main(
        [
            "export",
            "--topology",
            str(path),
            "--out-dir",
            str(out_dir),
            "--exporters",
            "manifest",
        ]
    ) == 2
    assert "canvas_position" in capsys.readouterr().err
    assert not (out_dir / "pt_wiring_manifest.json").exists()


def test_empty_topology_exports_without_crashing(tmp_path):
    empty = {
        "schema_version": "1.0",
        "nodes": [],
        "links": [],
        "source": {},
        "_validation": {"checks": [], "discrepancies": []},
    }
    results = run_exporters(
        ["manifest", "ios-bundle", "json-bundle"], empty, tmp_path
    )
    assert [result.exporter for result in results] == ["manifest", "ios-bundle", "json-bundle"]
    assert all(not result.skipped for result in results)
    manifest = read_json(tmp_path / "pt_wiring_manifest.json")
    assert manifest["devices"] == [] and manifest["cables"] == []
    assert (tmp_path / "topology_report.md").stat().st_size > 0


def test_cli_list_exporters(capsys):
    assert main(["export", "--list-exporters"]) == 0
    output = capsys.readouterr().out
    assert "manifest:" in output
    assert "ios-bundle:" in output
    assert "json-bundle:" in output


def _example_paths():
    root = Path(__file__).resolve().parents[1] / "examples"
    return root / "topology.example.json", root / "validation.example.json"


def test_cli_export_selected_exporters(tmp_path):
    topology_path, validation_path = _example_paths()
    out_dir = tmp_path / "exports"
    assert main(
        [
            "export",
            "--topology",
            str(topology_path),
            "--validation",
            str(validation_path),
            "--out-dir",
            str(out_dir),
            "--exporters",
            "manifest,ios-bundle,json-bundle",
        ]
    ) == 0
    assert (out_dir / "pt_wiring_manifest.json").exists()
    assert (out_dir / "pt_script_commands.txt").exists()
    assert (out_dir / "topology_report.md").exists()
    assert (out_dir / "topology.json").exists()
    assert (out_dir / "validation.json").exists()
    assert (out_dir / "ios_configs" / "ios_bundle.txt").exists()


def test_cli_export_unknown_exporter_exits_nonzero(tmp_path, capsys):
    topology_path, validation_path = _example_paths()
    out_dir = tmp_path / "exports"
    assert main(
        [
            "export",
            "--topology",
            str(topology_path),
            "--validation",
            str(validation_path),
            "--out-dir",
            str(out_dir),
            "--exporters",
            "unknown-adapter,manifest",
        ]
    ) == 2
    captured = capsys.readouterr()
    assert "unknown exporter 'unknown-adapter'" in captured.err
    assert "available:" in captured.err
    assert not (out_dir / "pt_wiring_manifest.json").exists()


def test_cli_all_with_selected_exporters(tmp_path, monkeypatch):
    responses = {
        "ip -j -4 addr show": CommandResult(stdout=IP_ADDR),
        "ip -j -4 route show": CommandResult(stdout=IP_ROUTE),
        "ip -j -4 neigh show": CommandResult(stdout=IP_NEIGH),
        "traceroute -n -w 1 -q 1 -m 8 192.168.1.1": CommandResult(stdout=TRACE_GATEWAY),
        "traceroute -n -w 1 -q 1 -m 8 8.8.8.8": CommandResult(stdout=TRACE_EXTERNAL),
    }
    monkeypatch.setattr(
        "tracetopt.cli.CommandRunner", lambda timeout=5.0: FakeRunner(responses)
    )
    out_dir = tmp_path / "all"
    assert main(
        [
            "all",
            "--out-dir",
            str(out_dir),
            "--platform",
            "linux",
            "--offline",
            "--no-llm",
            "--exporters",
            "manifest,ios-bundle,json-bundle",
            "--targets",
            "8.8.8.8",
        ]
    ) == 0
    assert (out_dir / "discovery.json").exists()
    assert (out_dir / "topology.json").exists()
    assert (out_dir / "validation.json").exists()
    assert (out_dir / "pt_wiring_manifest.json").exists()
    assert (out_dir / "ios_configs" / "ios_bundle.txt").exists()
