"""Command-line interface for TraceToPT.

Usage examples are in README.md.  Every subcommand writes JSON/Markdown/text
files; nothing is printed as a substitute for the artifacts.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .discovery import discover
from .discovery.oui import load_oui_file
from .discovery.runner import CommandRunner
from .exporters import (
    ExportError,
    available_exporters,
    get_exporter,
    load_exporters,
    run_exporters,
)
from .exporters.base import ExportResult, require_exportable_topology
from .io_utils import read_json, write_json, write_text
from .ios import generate_ios_configs, join_ios_configs
from .models import Observations
from .packet_tracer import build_wiring_manifest, render_script_commands
from .refine import refine_topology, render_refinement_report
from .report import render_report
from .topology import build_topology
from .validation import validate_topology

DEFAULT_OUT_DIR = Path("tracetopt_output")
DEFAULT_EXPORTERS = ("json-bundle", "ios-bundle", "manifest")


def _add_runner_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--timeout", type=float, default=5.0, help="timeout in seconds per host command"
    )
    parser.add_argument(
        "--platform",
        choices=["auto", "linux", "windows"],
        default="auto",
        help="override the command syntax used for discovery",
    )


def _parse_exporter_names(spec: str | list[str] | None) -> list[str]:
    if not spec:
        return []
    values = [spec] if isinstance(spec, str) else spec
    names: list[str] = []
    for value in values:
        names.extend(part.strip() for part in value.split(",") if part.strip())
    return names


def _print_exporters() -> None:
    for name in available_exporters():
        exporter = get_exporter(name)
        patterns = ", ".join(exporter.output_patterns)
        print(f"{name}: {exporter.description} [{patterns}]")


def _validate_exporters(names: list[str]) -> list[str]:
    """Return clear error messages for unknown exporter names."""

    _adapters, errors = load_exporters(names)
    return [str(error) for error in errors]


def _report_results(results: list[ExportResult]) -> None:
    for result in results:
        if result.skipped:
            print(f"SKIP {result.exporter}: {result.reason}")
        else:
            suffix = f" ({result.reason})" if result.reason else ""
            print(f"OK {result.exporter}: {len(result.files)} file(s){suffix}")


def _platform_token(value: str) -> str | None:
    return None if value == "auto" else value


def _load_oui(path: str | None):
    return load_oui_file(path) if path else None


def _write_ios(topology: dict, out_dir: Path) -> None:
    require_exportable_topology(topology, "ios")
    configs = generate_ios_configs(topology)
    ios_dir = out_dir / "ios_configs"
    ios_dir.mkdir(parents=True, exist_ok=True)
    for node_id, config_text in configs.items():
        write_text(ios_dir / f"{node_id}.cfg", config_text)
    write_text(ios_dir / "all.cfg", join_ios_configs(topology, configs))


def _write_refinement(topology: dict, out_dir: Path, llm_enabled: bool = True) -> dict:
    refined = refine_topology(topology, llm_enabled=llm_enabled)
    write_json(out_dir / "refined_topology.json", refined)
    write_text(out_dir / "refinement_report.md", render_refinement_report(refined))
    return refined


def _write_exports(topology: dict, out_dir: Path, coordinates: dict | None = None) -> None:
    context = dict(topology)
    if coordinates is not None:
        context["_coordinates"] = coordinates
    require_exportable_topology(context, "export-pt")
    manifest = build_wiring_manifest(context)
    write_json(out_dir / "pt_wiring_manifest.json", manifest)
    write_text(out_dir / "pt_script_commands.txt", render_script_commands(topology, manifest))


def _command_discover(args: argparse.Namespace) -> int:
    runner = CommandRunner(timeout=args.timeout)
    observations = discover(
        runner=runner,
        targets=args.targets,
        max_hops=args.max_hops,
        platform_token=_platform_token(args.platform),
        skip_traces=args.skip_trace,
    )
    target = write_json(args.out, observations.to_dict())
    print(f"Discovered {len(observations.interfaces)} interface(s), "
          f"{len(observations.routes)} route(s), "
          f"{len(observations.neighbors)} neighbour(s), "
          f"{len(observations.traces)} trace(s) -> {target}")
    return 0


def _command_build(args: argparse.Namespace) -> int:
    observations = Observations.from_dict(read_json(args.discovery))
    topology = build_topology(observations, oui_table=_load_oui(args.oui_file))
    out_dir = Path(args.out_dir)
    target = write_json(out_dir / "topology.json", topology)
    _write_ios(topology, out_dir)
    write_text(out_dir / "topology_report.md", render_report(topology))
    print(
        f"Built topology with {topology['summary']['node_count']} node(s) and "
        f"{topology['summary']['link_count']} link(s) -> {target}"
    )
    return 0


def _command_ios(args: argparse.Namespace) -> int:
    topology = read_json(args.topology)
    out_dir = Path(args.out_dir)
    try:
        _write_ios(topology, out_dir)
    except ExportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {len(generate_ios_configs(topology))} IOS snippet(s) to {out_dir / 'ios_configs'}")
    return 0


def _command_validate(args: argparse.Namespace) -> int:
    topology = read_json(args.topology)
    runner = CommandRunner(timeout=args.timeout)
    report = validate_topology(
        topology,
        runner=runner,
        perform_reachability=not args.offline,
        platform_token=_platform_token(args.platform),
    )
    target = write_json(args.out, report.to_dict())
    print(
        f"Validation: {len(report.checks)} check(s), "
        f"{len(report.discrepancies)} discrepancy(s) -> {target}"
    )
    return 0


def _command_export_pt(args: argparse.Namespace) -> int:
    topology = read_json(args.topology)
    coordinates = read_json(args.coordinates) if args.coordinates else None
    out_dir = Path(args.out_dir)
    try:
        _write_exports(topology, out_dir, coordinates=coordinates)
    except ExportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Packet Tracer artifacts written to {out_dir}")
    return 0


def _command_export(args: argparse.Namespace) -> int:
    if args.list_exporters:
        _print_exporters()
        return 0
    names = _parse_exporter_names(args.exporters) or list(DEFAULT_EXPORTERS)
    errors = _validate_exporters(names)
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 2
    context = dict(read_json(args.topology))
    if args.validation:
        context["_validation"] = read_json(args.validation)
    if args.coordinates:
        context["_coordinates"] = read_json(args.coordinates)
    try:
        results = run_exporters(names, context, Path(args.out_dir))
    except ExportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    _report_results(results)
    if args.strict and any(result.skipped for result in results):
        return 1
    return 0


def _command_refine(args: argparse.Namespace) -> int:
    topology = read_json(args.topology)
    out_dir = Path(args.out_dir)
    refined = _write_refinement(topology, out_dir, llm_enabled=not args.no_llm)
    meta = refined.get("refinement_meta") or {}
    print(
        f"Refinement mode: {meta.get('mode')}; "
        f"{len(meta.get('targets', {}).get('nodes', []))} node(s) and "
        f"{len(meta.get('targets', {}).get('links', []))} link(s) proposed -> {out_dir}"
    )
    return 0


def _command_all(args: argparse.Namespace) -> int:
    if args.list_exporters:
        _print_exporters()
        return 0
    names = _parse_exporter_names(args.exporters) or list(DEFAULT_EXPORTERS)
    errors = _validate_exporters(names)
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runner = CommandRunner(timeout=args.timeout)
    platform = _platform_token(args.platform)

    observations = discover(
        runner=runner,
        targets=args.targets,
        max_hops=args.max_hops,
        platform_token=platform,
        skip_traces=args.skip_trace,
    )
    write_json(out_dir / "discovery.json", observations.to_dict())
    topology = build_topology(observations, oui_table=_load_oui(args.oui_file))
    _write_ios(topology, out_dir)

    validation = validate_topology(
        topology,
        runner=runner,
        perform_reachability=not args.offline,
        platform_token=platform,
    )
    context = dict(topology)
    context["_validation"] = validation.to_dict()
    try:
        results = run_exporters(names, context, out_dir)
    except ExportError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if args.refine:
        _write_refinement(topology, out_dir, llm_enabled=not args.no_llm)

    written = [path for result in results for path in result.files]
    print(
        f"Discovery: {len(observations.interfaces)} interface(s), "
        f"{len(observations.neighbors)} neighbour(s), {len(observations.traces)} trace(s)"
    )
    print(
        f"Validation: {len(validation.checks)} check(s), "
        f"{len(validation.discrepancies)} discrepancy(s)"
    )
    _report_results(results)
    print(f"Artifacts: {len(written)} file(s) from {len(results)} exporter(s) -> {out_dir}")

    if args.strict:
        blocked = bool(validation.discrepancies) or any(result.skipped for result in results)
        print(f"Strict: {'fail' if blocked else 'pass'}")
        return 1 if blocked else 0
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracetopt",
        description="Passive network discovery to Cisco Packet Tracer planning artifacts.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_discover = sub.add_parser("discover", help="collect read-only discovery data")
    p_discover.add_argument("--out", default="discovery.json")
    p_discover.add_argument("--targets", nargs="*", default=[], help="extra traceroute targets")
    p_discover.add_argument("--max-hops", type=int, default=8)
    p_discover.add_argument(
        "--skip-trace", action="store_true", help="skip traceroute discovery"
    )
    _add_runner_args(p_discover)
    p_discover.set_defaults(func=_command_discover)

    p_build = sub.add_parser("build", help="build topology.json, IOS snippets and topology_report.md")
    p_build.add_argument("--discovery", default="discovery.json")
    p_build.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_build.add_argument("--oui-file", help="user-supplied OUI JSON mapping")
    p_build.set_defaults(func=_command_build)

    p_ios = sub.add_parser("ios", help="write starter IOS snippets from a topology")
    p_ios.add_argument("--topology", default="tracetopt_output/topology.json")
    p_ios.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_ios.set_defaults(func=_command_ios)

    p_validate = sub.add_parser("validate", help="validate a topology against live checks")
    p_validate.add_argument("--topology", default="tracetopt_output/topology.json")
    p_validate.add_argument("--out", default="validation.json")
    p_validate.add_argument("--offline", action="store_true", help="skip live ICMP probes")
    _add_runner_args(p_validate)
    p_validate.set_defaults(func=_command_validate)

    p_export = sub.add_parser("export-pt", help="write Packet Tracer planning artifacts")
    p_export.add_argument("--topology", default="tracetopt_output/topology.json")
    p_export.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_export.add_argument("--coordinates", help="JSON map of node id to {x, y}")
    p_export.set_defaults(func=_command_export_pt)

    p_export_new = sub.add_parser("export", help="run selected topology exporters")
    p_export_new.add_argument("--topology", default="tracetopt_output/topology.json")
    p_export_new.add_argument("--validation", help="validation.json for the json-bundle adapter")
    p_export_new.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_export_new.add_argument(
        "--exporters",
        action="append",
        help="exporter name; repeat or use a comma-separated list",
    )
    p_export_new.add_argument("--coordinates", help="JSON map of node id to {x, y}")
    p_export_new.add_argument(
        "--strict", action="store_true", help="non-zero exit on skipped exporters"
    )
    p_export_new.add_argument(
        "--list-exporters", action="store_true", help="list registered exporters and exit"
    )
    p_export_new.set_defaults(func=_command_export)

    p_refine = sub.add_parser("refine", help="propose PT models, cables, layouts and IOS comments")
    p_refine.add_argument("--topology", default="tracetopt_output/topology.json")
    p_refine.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_refine.add_argument(
        "--no-llm", action="store_true", help="force deterministic rules even if an endpoint is configured"
    )
    p_refine.set_defaults(func=_command_refine)

    p_all = sub.add_parser("all", help="run discovery, build, validation and export")
    p_all.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p_all.add_argument("--targets", nargs="*", default=[])
    p_all.add_argument("--max-hops", type=int, default=8)
    p_all.add_argument(
        "--skip-trace", action="store_true", help="skip traceroute discovery"
    )
    p_all.add_argument("--offline", action="store_true", help="skip live ICMP probes")
    p_all.add_argument("--oui-file")
    p_all.add_argument("--refine", action="store_true", help="also write refinement proposals")
    p_all.add_argument(
        "--exporters",
        action="append",
        help="exporter name; repeat or use a comma-separated list",
    )
    p_all.add_argument(
        "--list-exporters", action="store_true", help="list registered exporters and exit"
    )
    p_all.add_argument(
        "--strict",
        action="store_true",
        help="non-zero exit on validation discrepancies or skipped exporters",
    )
    p_all.add_argument("--no-llm", action="store_true", help="force deterministic rules")
    _add_runner_args(p_all)
    p_all.set_defaults(func=_command_all)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        print(f"Error: input file not found: {exc.filename or exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(
            f"Error: invalid JSON input: {exc.msg} at line {exc.lineno} column {exc.colno}",
            file=sys.stderr,
        )
        return 2
    except ValueError as exc:
        print(f"Error: invalid input: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
