from __future__ import annotations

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
from tracetopt.io_utils import read_json, write_json


def test_cli_version_matches_package(capsys):
    from tracetopt import __version__

    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def _fake_runner_factory():
    responses = {
        "ip -j -4 addr show": CommandResult(stdout=IP_ADDR),
        "ip -j -4 route show": CommandResult(stdout=IP_ROUTE),
        "ip -j -4 neigh show": CommandResult(stdout=IP_NEIGH),
        "traceroute -n -w 1 -q 1 -m 8 192.168.1.1": CommandResult(stdout=TRACE_GATEWAY),
        "traceroute -n -w 1 -q 1 -m 8 8.8.8.8": CommandResult(stdout=TRACE_EXTERNAL),
    }
    return lambda timeout=5.0: FakeRunner(responses)


def test_cli_discover_build_validate_export(tmp_path, monkeypatch):
    monkeypatch.setattr("tracetopt.cli.CommandRunner", _fake_runner_factory())
    discovery_path = tmp_path / "discovery.json"
    out_dir = tmp_path / "out"

    assert main(["discover", "--platform", "linux", "--targets", "8.8.8.8", "--out", str(discovery_path)]) == 0
    assert discovery_path.exists()
    assert main(["build", "--discovery", str(discovery_path), "--out-dir", str(out_dir)]) == 0

    topology = read_json(out_dir / "topology.json")
    assert topology["summary"]["node_count"] >= 4
    assert (out_dir / "topology_report.md").exists()
    assert (out_dir / "ios_configs" / "all.cfg").exists()

    assert main(
        [
            "ios",
            "--topology",
            str(out_dir / "topology.json"),
            "--out-dir",
            str(out_dir),
        ]
    ) == 0
    ios_text = (out_dir / "ios_configs" / "all.cfg").read_text(encoding="utf-8")
    assert ios_text.count("REVIEW BEFORE APPLYING") == topology["summary"]["node_count"]

    validation_path = tmp_path / "validation.json"
    assert main(
        [
            "validate",
            "--topology",
            str(out_dir / "topology.json"),
            "--out",
            str(validation_path),
            "--offline",
            "--platform",
            "linux",
        ]
    ) == 0
    validation = read_json(validation_path)
    assert any(c["name"] == "reachability" and c["status"] == "skip" for c in validation["checks"])

    assert main(["export-pt", "--topology", str(out_dir / "topology.json"), "--out-dir", str(out_dir)]) == 0
    manifest = read_json(out_dir / "pt_wiring_manifest.json")
    assert manifest["cables"]
    assert (out_dir / "pt_script_commands.txt").read_text(encoding="utf-8").startswith("=====")


def test_cli_refine_writes_artifacts(tmp_path, monkeypatch):
    for key in ("TRACETOPT_LLM_BASE_URL", "OPENAI_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    topology_path = tmp_path / "topology.json"
    write_json(
        topology_path,
        {
            "schema_version": "1.0",
            "generated_at": "fixed",
            "source": {},
            "nodes": [
                {
                    "id": "node_local",
                    "label": "host",
                    "role": "host",
                    "addresses": ["192.0.2.10/24"],
                    "confidence": {"score": 1.0, "level": "high", "reasons": []},
                    "pt_mapping": {"device_type": "pc", "pt_model": "PC-PT"},
                }
            ],
            "links": [],
            "warnings": [],
        },
    )
    out_dir = tmp_path / "refined"
    assert main(
        ["refine", "--topology", str(topology_path), "--out-dir", str(out_dir), "--no-llm"]
    ) == 0
    refined = read_json(out_dir / "refined_topology.json")
    assert refined["refinement_meta"]["mode"] == "rules"
    assert (out_dir / "refinement_report.md").exists()


def test_cli_refine_sample_fixture_uses_rules(tmp_path):
    sample = Path(__file__).resolve().parents[1] / "examples" / "sample_topology.json"
    out_dir = tmp_path / "refined"
    assert main(
        ["refine", "--topology", str(sample), "--out-dir", str(out_dir), "--no-llm"]
    ) == 0
    refined = read_json(out_dir / "refined_topology.json")
    assert refined["refinement_meta"]["mode"] == "rules"
    assert refined["source"] == read_json(sample)["source"]
    assert (out_dir / "refinement_report.md").exists()


def test_cli_build_rejects_malformed_discovery(tmp_path, capsys):
    path = write_json(tmp_path / "discovery.json", {"interfaces": "abc"})
    assert main(["build", "--discovery", str(path), "--out-dir", str(tmp_path / "out")]) == 2
    captured = capsys.readouterr()
    assert "interfaces" in captured.err
    assert "Traceback" not in captured.err


def test_cli_build_rejects_non_object_oui_file(tmp_path, capsys):
    discovery = write_json(
        tmp_path / "discovery.json",
        {"host": {}, "interfaces": [], "routes": [], "neighbors": [], "traces": []},
    )
    oui = write_json(tmp_path / "oui.json", ["not", "an", "object"])
    assert main(
        [
            "build",
            "--discovery",
            str(discovery),
            "--out-dir",
            str(tmp_path / "out"),
            "--oui-file",
            str(oui),
        ]
    ) == 2
    captured = capsys.readouterr()
    assert "OUI" in captured.err
    assert "Traceback" not in captured.err


def test_cli_missing_input_file_reports_clean_error(tmp_path, capsys):
    code = main(
        [
            "export",
            "--topology",
            str(tmp_path / "missing.json"),
            "--out-dir",
            str(tmp_path / "out"),
        ]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "not found" in captured.err
    assert "Traceback" not in captured.err


def test_cli_invalid_json_reports_clean_error(tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    code = main(["ios", "--topology", str(path), "--out-dir", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert "invalid JSON" in captured.err
    assert "Traceback" not in captured.err


def test_cli_ios_rejects_path_traversal_node_id(tmp_path, capsys):
    topology = {
        "schema_version": "1.0",
        "nodes": [{"id": "../../escape", "addresses": ["192.0.2.10/24"]}],
        "links": [],
    }
    path = write_json(tmp_path / "topology.json", topology)
    out_dir = tmp_path / "out"
    assert main(["ios", "--topology", str(path), "--out-dir", str(out_dir)]) == 2
    assert "Error:" in capsys.readouterr().err
    assert not (tmp_path / "escape.cfg").exists()


def test_cli_discover_skip_trace_writes_no_hops(tmp_path, monkeypatch):
    monkeypatch.setattr("tracetopt.cli.CommandRunner", _fake_runner_factory())
    target = tmp_path / "discovery.json"
    assert main(
        ["discover", "--platform", "linux", "--skip-trace", "--out", str(target)]
    ) == 0
    assert read_json(target)["traces"] == []


def test_cli_all_list_exporters_skips_network(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("network scan must not run for --list-exporters")

    monkeypatch.setattr("tracetopt.cli.CommandRunner", forbidden)
    assert main(["all", "--list-exporters"]) == 0
    output = capsys.readouterr().out
    assert "json-bundle: Normalized topology.json and validation.json" in output
    assert "ios-bundle:" in output
    assert "manifest:" in output


def test_cli_all_unknown_exporter_exits_nonzero(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("network scan must not run for unknown exporters")

    monkeypatch.setattr("tracetopt.cli.CommandRunner", forbidden)
    assert main(["all", "--out-dir", str(tmp_path), "--exporters", "bogus"]) == 2
    captured = capsys.readouterr()
    assert "unknown exporter 'bogus'" in captured.err
    assert "available:" in captured.err


def test_cli_all_repeated_exporter_flags(tmp_path, monkeypatch):
    monkeypatch.setattr("tracetopt.cli.CommandRunner", _fake_runner_factory())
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
            "manifest",
            "--exporters",
            "ios-bundle",
            "--targets",
            "8.8.8.8",
        ]
    ) == 0
    assert (out_dir / "discovery.json").exists()
    assert (out_dir / "pt_wiring_manifest.json").exists()
    assert (out_dir / "topology_report.md").exists()
    assert not (out_dir / "topology.json").exists()
    assert (out_dir / "ios_configs" / "all.cfg").exists()


def test_cli_all_strict_exit_behavior(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("tracetopt.cli.CommandRunner", _fake_runner_factory())
    out_dir = tmp_path / "all"
    base = [
        "all",
        "--out-dir",
        str(out_dir),
        "--platform",
        "linux",
        "--targets",
        "8.8.8.8",
    ]
    assert main(base + ["--offline", "--strict"]) == 0
    assert main(base + ["--strict"]) == 1
    assert "Strict: fail" in capsys.readouterr().out


def test_cli_all_offline_is_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr("tracetopt.cli.CommandRunner", _fake_runner_factory())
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
            "--refine",
            "--targets",
            "8.8.8.8",
        ]
    ) == 0
    required = [
        "discovery.json",
        "topology.json",
        "validation.json",
        "topology_report.md",
        "pt_wiring_manifest.json",
        "pt_script_commands.txt",
        "ios_configs/all.cfg",
        "refined_topology.json",
        "refinement_report.md",
    ]
    for name in required:
        assert (out_dir / name).exists(), name
    report = (out_dir / "topology_report.md").read_text(encoding="utf-8")
    assert "## Validation" in report
    assert isinstance(json.loads((out_dir / "topology.json").read_text(encoding="utf-8")), dict)
