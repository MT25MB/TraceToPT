from __future__ import annotations

from pathlib import Path

import pytest

from tracetopt.exporters import available_exporters
from tracetopt.gui import (
    DEFAULT_EXPORTERS,
    GuiWindow,
    RunOptions,
    execute_options,
    main,
    parse_targets,
    read_report,
    sample_topology_path,
    viewer_path,
)


def _root_or_skip():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display for tkinter")
    root.withdraw()
    return root


def test_export_argv_includes_selected_flags():
    options = RunOptions(
        topology="topology.json",
        validation="validation.json",
        out_dir="out",
        exporters=["manifest"],
        strict=True,
    )
    assert options.export_argv() == [
        "export",
        "--topology",
        "topology.json",
        "--out-dir",
        "out",
        "--exporters",
        "manifest",
        "--validation",
        "validation.json",
        "--strict",
    ]


def test_discovery_argv_includes_refine_and_strict():
    options = RunOptions(
        out_dir="out",
        exporters=["json-bundle", "manifest"],
        refine=True,
        strict=True,
        offline=True,
        discover=True,
        targets=["192.0.2.1", "198.51.100.1"],
    )
    assert options.discovery_argv() == [
        "all",
        "--out-dir",
        "out",
        "--exporters",
        "json-bundle,manifest",
        "--offline",
        "--refine",
        "--strict",
        "--targets",
        "192.0.2.1",
        "198.51.100.1",
    ]


def test_commands_add_refine_stage_after_export():
    options = RunOptions(topology="topology.json", refine=True)
    commands = options.commands()
    assert commands[0][0] == "export"
    assert commands[1][:2] == ["refine", "--topology"]


def test_validation_requires_topology_and_exporter():
    errors = RunOptions(topology=None, exporters=[]).validate()
    assert any("topology.json" in error for error in errors)
    assert any("exporter" in error for error in errors)


def test_validation_rejects_missing_file_and_unknown_exporter(tmp_path):
    errors = RunOptions(topology=str(tmp_path / "missing.json"), exporters=["nope"]).validate()
    assert any("not found" in error for error in errors)
    assert any("Unknown exporter" in error for error in errors)


def test_parse_targets_accepts_commas_and_spaces():
    assert parse_targets(" 192.0.2.1, 198.51.100.1 ") == ["192.0.2.1", "198.51.100.1"]


def test_parse_targets_empty():
    assert parse_targets("  ") == []


def test_resource_paths_exist_in_checkout():
    sample = sample_topology_path()
    viewer = viewer_path()
    assert sample is not None and sample.is_file()
    assert viewer is not None and viewer.is_file()


def test_read_report_missing_file_returns_note(tmp_path):
    text = read_report(tmp_path, "topology_report.md")
    assert "has not been written" in text


def test_execute_options_smoke(tmp_path):
    root = Path(__file__).resolve().parents[1]
    options = RunOptions(
        topology=str(root / "examples" / "sample_topology.json"),
        validation=str(root / "examples" / "validation.example.json"),
        out_dir=str(tmp_path),
        exporters=["manifest", "ios-bundle"],
    )
    code, log = execute_options(options)
    assert code == 0, log
    assert (tmp_path / "pt_wiring_manifest.json").exists()
    assert (tmp_path / "pt_script_commands.txt").exists()
    assert (tmp_path / "topology_report.md").exists()
    assert "OK manifest" in log


def test_execute_options_reports_validation_errors(tmp_path):
    code, log = execute_options(RunOptions(topology=None, out_dir=str(tmp_path)))
    assert code == 2
    assert "Error:" in log


def test_execute_options_survives_string_systemexit(tmp_path, monkeypatch):
    from tracetopt import cli

    def raise_exit(argv):
        raise SystemExit("fatal message")

    monkeypatch.setattr(cli, "main", raise_exit)
    topology = tmp_path / "topology.json"
    topology.write_text("{}", encoding="utf-8")
    code, log = execute_options(
        RunOptions(topology=str(topology), out_dir=str(tmp_path / "out"), exporters=["manifest"])
    )
    assert code == 1
    assert "fatal message" in log


def test_window_lists_registered_exporters():
    root = _root_or_skip()
    try:
        window = GuiWindow(root)
        assert set(window.exporter_vars) == set(available_exporters())
        assert {
            name for name, var in window.exporter_vars.items() if var.get()
        } == set(DEFAULT_EXPORTERS)
        ok, details = window.self_check()
        assert ok, details
    finally:
        root.destroy()


def test_gui_self_check_entrypoint():
    pytest.importorskip("tkinter")
    code = main(["--self-check"])
    if code == 2:
        pytest.skip("no display for tkinter")
    assert code == 0
