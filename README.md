# TraceToPT

TraceToPT is an open-source Python tool and interactive HTML/SVG viewer that
turns a **bounded, read-only inspection of the host you run it on** into a
planning artifact for Cisco Packet Tracer labs.

It collects local IPv4 interfaces, the routing table, the ARP/neighbour cache
and a small number of traceroute hops; builds a `topology.json` graph with
per-node/per-link confidence scores and `pt_mapping` fields; generates starter
Cisco IOS snippets and a Markdown report; validates the graph against bounded
reachability probes and route/graph discrepancies; and exports a Packet Tracer
wiring manifest plus annotated setup commands.

> **Read this before using the output:** the topology is a *hypothesis*, not an
> inventory. See [What discovery can and cannot see](#what-discovery-can-and-cannot-see)
> and [Packet Tracer is a simulator](#packet-tracer-is-a-simulator).

Project site: https://mt25mb.github.io/TraceToPT/ (source in [`site/`](site/README.md)).

## Repository layout

```
src/tracetopt/        Python package (discovery, graph, IOS, report, validation, PT export, optional refinement)
web/topology_viewer.html   standalone interactive HTML/SVG visualizer
examples/             generated sample outputs (no live network required)
tests/                deterministic unit tests with mocked subprocess output
pyproject.toml        package metadata, CLI entry point, pytest config
.github/workflows/ci.yml   pytest across supported Python versions
```

`examples/sample_topology.json` is an anonymized fixture built with the same
function as live output. It uses RFC 5737 documentation addresses and invented
MAC addresses. The static site loads a copy from `site/sample_topology.json`.

## Installation

Requires Python 3.10+ and no third-party runtime dependencies.

```bash
python -m pip install -e ".[dev]"     # dev extra adds pytest and ruff
```

### Windows executable

Two single-file executables can be built with PyInstaller: `tracetopt.exe` for
the CLI and `tracetopt-gui.exe` for the desktop GUI. They bundle Python and the
built-in exporters, so the target machine needs no Python install. Build them
on Windows from the repository root:

```powershell
python -m pip install pyinstaller
python -m PyInstaller packaging/windows/tracetopt.spec --clean --noconfirm
```

The output is `dist\tracetopt.exe` and `dist\tracetopt-gui.exe`. Run the CLI
like the module:

```powershell
.\dist\tracetopt.exe --version
.\dist\tracetopt.exe all --list-exporters
.\dist\tracetopt.exe export --topology examples\topology.example.json `
  --validation examples\validation.example.json --out-dir C:\Temp\lab `
  --exporters json-bundle,ios-bundle,manifest
```

Launch the GUI by double-clicking `tracetopt-gui.exe`, or run its self-check
from a terminal:

```powershell
$proc = Start-Process .\dist\tracetopt-gui.exe -ArgumentList '--self-check' -Wait -PassThru
$proc.ExitCode
```

The executables are unsigned, so Windows SmartScreen may warn on first run.
Use "More info" then "Run anyway" only for a build you trust. The one-file
build unpacks into a temporary directory at startup, so it starts slower than
the Python install. The release workflow builds both executables on Windows
and attaches them to `v*` releases.

### Desktop GUI

`tracetopt-gui` (or `python -m tracetopt.gui`) is a small tkinter window. It can
pick a `topology.json` or the sample, set an output folder, toggle refinement,
strict exit codes, offline probes, and exporters, then run the matching CLI
commands. It shows `topology_report.md` and `pt_script_commands.txt` in tabs and
opens the topology visualizer in the browser. Live discovery asks for
confirmation first. tkinter ships with Python on Windows and macOS; on Linux
install your distribution's `python3-tk` package.

## Quickstart

```bash
# One-shot run (discovery -> graph -> IOS/report -> validation -> PT exports)
python -m tracetopt all --out-dir lab_output

# Skip live ICMP probes (fully offline validation of an existing graph)
python -m tracetopt all --out-dir lab_output --offline

# Or run the stages separately
python -m tracetopt discover --out discovery.json --targets 198.51.100.10 --max-hops 8
python -m tracetopt build --discovery discovery.json --out-dir lab_output
python -m tracetopt ios --topology lab_output/topology.json --out-dir lab_output
python -m tracetopt validate --topology lab_output/topology.json --out validation.json
python -m tracetopt export-pt --topology lab_output/topology.json --out-dir lab_output

# Optional: propose PT models, cable types, tier layouts and IOS comments
python -m tracetopt refine --topology lab_output/topology.json --out-dir lab_output --no-llm
```

Commands:

| Command | Purpose |
| --- | --- |
| `discover` | Read interfaces, routes, neighbours and bounded traceroute hops into `discovery.json` |
| `build` | Turn `discovery.json` into `topology.json`, IOS snippets and `topology_report.md` |
| `ios` | Regenerate `ios_configs/` from an existing `topology.json` |
| `validate` | Check a topology with bounded ICMP probes and route/graph checks, then write `validation.json` |
| `export` | Run selected exporters against an existing `topology.json` |
| `export-pt` | Write `pt_wiring_manifest.json` and `pt_script_commands.txt` |
| `refine` | Propose models, cables, layout and IOS comments; write `refined_topology.json` |
| `all` | Run discovery, build, validation, export and optional refinement in one pass |

### Exporters

Output formats live in `src/tracetopt/exporters/`. Core discovery, validation,
and IOS generation stay independent of the writers.

| Exporter | Files |
| --- | --- |
| `manifest` | `pt_wiring_manifest.json`, `pt_script_commands.txt` |
| `ios-bundle` | `topology_report.md`, `ios_configs/<node_id>.ios`, `ios_configs/ios_bundle.txt` |
| `json-bundle` | `topology.json`, `validation.json` (needs validation data) |

```bash
python -m tracetopt export --list-exporters
python -m tracetopt export --topology lab_output/topology.json \
    --validation lab_output/validation.json --exporters manifest,ios-bundle
python -m tracetopt all --out-dir lab_output --exporters manifest,ios-bundle,json-bundle
```

`--exporters` accepts comma-separated names or repeated flags. Unknown names
are rejected before any network scan with exit code 2 and a message listing
the available names. The topology is checked before any exporter writes a file.
A bad `canvas_position`, duplicate node id, or link to a missing node is
reported with the field name and exits with code 2. Exporters that are
registered but missing configuration are skipped in the run summary. `--strict`
makes `all` or `export` return exit code 1 when validation reports discrepancies
or an exporter is skipped.
`--list-exporters` prints each adapter's files and exits without scanning.

Third-party adapters can call `register()` or use the `tracetopt.exporters`
entry-point group. Packet Tracer automation belongs in a separate optional
adapter, so it cannot break a default run.

### Writing a custom exporter

See [`examples/custom_exporter.py`](examples/custom_exporter.py) for a complete
adapter. It subclasses `BaseExporter`, declares `name`, `description`,
`output_extensions`, and `output_patterns`, then implements
`export(topology, out_dir) -> ExportResult`. It calls
`require_exportable_topology()` before writing so a malformed topology fails
before any file is created. Nothing in discovery, validation, or IOS generation
needs to change.

```python
from tracetopt.exporters import register
from examples.custom_exporter import MarkdownSummaryExporter

register(MarkdownSummaryExporter)
# Now "markdown-summary" is valid in --exporters.
```

An optional local Packet Tracer automation adapter can follow the same shape.
Keep its configuration in environment variables and raise `ExportError` with a
`missing_dependency` when it is not configured. An unconfigured adapter is
skipped in the summary without stopping the other exporters.

Useful flags:

- `--platform linux|windows` overrides command syntax (helpful when generating
  examples on a machine whose OS differs from the target lab).
- `--timeout SECONDS` bounds each host command (default 5s).
- `--skip-trace` leaves traceroute out of discovery, including the default
  gateway probe.
- `--oui-file custom_oui.json` supplies your own OUI mapping. The bundled OUI
  table is a small illustrative sample, **not** the IEEE registry.
- `--coordinates coords.json` feeds exported viewer coordinates into the PT
  wiring manifest.

### Outputs

| File | Purpose |
| --- | --- |
| `discovery.json` | Raw observations with host/platform metadata |
| `topology.json` | Nodes, links, confidence blocks, `pt_mapping`, route/trace observations |
| `validation.json` | Checks, discrepancies and bounded reachability results |
| `topology_report.md` | Human-readable Markdown report with the validation results |
| `ios_configs/<node_id>.cfg`, `ios_configs/all.cfg` | Starter Cisco IOS snippets |
| `pt_wiring_manifest.json` | Devices, ports, cables, evidence and layout metadata |
| `pt_script_commands.txt` | Annotated placement, cabling and CLI steps |
| `refined_topology.json` | Optional proposals under per-node/link `inferred` blocks |
| `refinement_report.md` | Readable summary of the proposals and their sources |

### HTML viewer

Open `web/topology_viewer.html` in a browser and load `topology.json` with the
file picker. When the folder is served over HTTP(S), `topology.json` next to the
page is loaded automatically.

Features: pointer dragging with **20px grid snapping**, wheel zoom and
background panning, device-type node shapes (router hexagon, switch square, PC
pill, server rack, unknown dashed), confidence badges, a detail panel with
evidence, Packet Tracer mapping, connections and IOS commands, **Copy IOS
commands** using the clipboard with a manual-select fallback, keyboard
selection/arrow-key movement, node filtering, fit-to-view, and **Export
coordinates** producing `topology_coordinates.json`.

Coordinates are schematic; they are not a physical floor plan.

## Optional AI/rule refinement

`refine.py` proposes improvements for low-confidence or ambiguous nodes and
links: better `pt_model` choices, Packet Tracer `cable_type` choices, a
role-tiered `canvas_position` layout, and starter IOS `ios_comment` lines.
It is **opt-in** and never rewrites telemetry:

- The input `source` block, node addresses/MACs/evidence/confidence, original
  `pt_mapping`, and link evidence/confidence are copied **unchanged**.
- Every proposal lives under a new per-node/link `inferred` block with
  `value`, `source` (`rules` or `llm`), `confidence` and `rationale`.
- `refinement_meta.raw_topology_sha256` lets you verify that the raw document
  was preserved. `mode` is `rules`, `llm`, or `rules-fallback`.

An OpenAI-compatible endpoint is optional. No third-party runtime dependency
is required; requests use the standard library.

```bash
# Ollama running locally
export TRACETOPT_LLM_BASE_URL=http://localhost:11434/v1
export TRACETOPT_LLM_MODEL=llama3.2
python -m tracetopt refine --topology lab_output/topology.json --out-dir lab_output

# OpenRouter, Gemini, Groq and Cerebras work through their OpenAI-compatible APIs.
# Set the key for the provider you use, plus a model available on that account.
export GROQ_API_KEY=...
export GROQ_MODEL=your-model
python -m tracetopt all --out-dir lab_output --refine
```

| Provider | Key variable | Model variable | Base URL used |
| --- | --- | --- | --- |
| Ollama | none | `TRACETOPT_LLM_MODEL` | `TRACETOPT_LLM_BASE_URL` |
| OpenRouter | `OPENROUTER_API_KEY` | `OPENROUTER_MODEL` | `https://openrouter.ai/api/v1` |
| Gemini | `GEMINI_API_KEY` or `GOOGLE_API_KEY` | `GEMINI_MODEL` or `GOOGLE_MODEL` | `https://generativelanguage.googleapis.com/v1beta/openai` |
| Groq | `GROQ_API_KEY` | `GROQ_MODEL` | `https://api.groq.com/openai/v1` |
| Cerebras | `CEREBRAS_API_KEY` | `CEREBRAS_MODEL` | `https://api.cerebras.ai/v1` |

Each provider also accepts a `*_BASE_URL` override. `TRACETOPT_*` takes
precedence over `OPENAI_*`, which takes precedence over provider variables.
`TRACETOPT_LLM_TIMEOUT` sets the request timeout in seconds.

For key rotation, set a comma-separated list instead of a single key, for
example `TRACETOPT_LLM_API_KEYS="key1,key2,key3"` or
`OPENROUTER_API_KEYS="key1,key2"`. The client uses the keys in round-robin
order across calls. A 401, 403, or 429 response moves to the next key. If every
key is exhausted, the tool falls back to deterministic rules.

If no endpoint is configured, is unreachable, or returns unusable JSON, the
tool falls back to deterministic rules and records the reason in
`refinement_meta.warnings`. `--no-llm` forces rules even when an endpoint is
configured.

LLM suggestions are checked against known node/link IDs and the allowed
model/cable values. Invalid fields are dropped and the rules baseline stays in
place. Proposals are hints, not facts. The model cannot see your cabling or
verify device identities.

## What discovery can and cannot see

TraceToPT uses only read-only host commands (`ip`, `ipconfig`, `route`,
`arp`, `traceroute`/`tracert`, `ping`). It does **not** sniff traffic in
promiscuous mode, send SNMP queries, or read CDP/LLDP. Consequences:

- **ARP reveals only same-subnet layer-2 neighbours.** Devices behind a router
  are invisible to the ARP cache. A `00:00:00:00:00:00` or incomplete entry is
  discarded.
- **Traceroute shows IP paths, not cabling.** Load balancing, MPLS tunnels,
  NAT and ICMP filtering can return inconsistent, anonymised (`*`) or
  misleading hops. A missing hop is not proof of a missing device.
- **The routing table is local.** It describes this host's next hops, not the
  whole network's routing design. A default route is often the only evidence
  for a gateway.
- **OUI lookups are hints.** A MAC prefix identifies a vendor allocation, not
  a device model, operating system or network role. The bundled table is
  deliberately small; provide your own via `--oui-file` for better hints.
- **Reachability checks are bounded.** One ICMP probe per address only tells
  you that an address answered *at that moment*. Firewalls commonly block it,
  so a failure is recorded as a discrepancy, not as proof the node is down.
- **Interface numbering and subnet masks may be assumptions.** Where a prefix
  is not observed, generated snippets use `/24` and say so explicitly.

Every node and link carries a `confidence` block (`score`, `level`, `reasons`)
so you can see which claims are strong and which are guesses. `high` ≥ 0.85,
`medium` ≥ 0.60, `low` < 0.60.

## Packet Tracer is a simulator

- Packet Tracer has **no supported import API** for live-discovered topology.
  `pt_wiring_manifest.json` and `pt_script_commands.txt` are planning artifacts
  you recreate by hand in the GUI.
- Device models (`2911`, `2960-24TT`, `PC-PT`, `Server-PT`, `Cloud-PT`) are
  placeholders chosen from role hints. Real hardware and module slots differ.
- Simulated IOS is a subset of real IOS. Some commands are unsupported in
  certain Packet Tracer versions, and timing/ARP/ICMP behaviour is not faithful.
- Generated configurations are **starters**. They do not encode VLAN design,
  authentication, STP/root-bridge choices, routing protocols or your addressing
  plan. Review every `VERIFY` and `ASSUMPTION` comment before pasting.
- NAT, VPNs, firewalls and load balancers can hide real topology; a flat graph
  in Packet Tracer is a teaching model, not a replication.

## Troubleshooting

**Permission errors.** On Linux, `ip addr`, `ip route`, and `ip neigh` work as a normal user. `ping` and `traceroute` may need a privileged binary or `CAP_NET_RAW`; install `iputils-ping` and `traceroute`, or grant the capability to the specific binary. macOS ships both commands and usually needs no extra setup. Windows uses `arp -a`, `route print`, and `tracert` from a normal shell. When a command is unavailable, TraceToPT records a warning and keeps the evidence it does have.

**An empty ARP table is normal.** ARP and the Linux neighbor table only show devices in the same broadcast domain. Entries expire, and a quiet host may not appear. Windows groups `arp -a` output by interface. macOS also uses `arp -a`, but reports incomplete entries differently. On macOS, interfaces come from `ifconfig` and routes from `netstat -rn -f inet`. WSL2 reports as Linux and uses `ip`; its NAT gateway appears in the routing table. To make a specific host appear, add it with `--targets` so a bounded probe runs. Treat a missing neighbor as unknown, not absent.

**Traceroute is not the same on every system.** Linux and macOS call `traceroute -n -w 1 -q 1 -m 8` (UDP probes by default). Windows calls `tracert -d -w 1000 -h 8` (ICMP by default). Firewalls drop these probes often, so `*` hops are expected. When generating example data on another OS, use `--platform linux` or `--platform windows` to select the command syntax, and raise `--timeout` on slow links.

**Packet Tracer scripts and IPC.** TraceToPT writes text files. It does not open a control channel to Packet Tracer. Some community integrations drive the application through local IPC on TCP port 39000, script modules, or an MCP bridge. Those paths are not part of the supported public API, vary by Packet Tracer version, and need their own setup. They are separate optional integrations, not something TraceToPT calls. There is no supported import format for `pt_wiring_manifest.json`, so devices and cables are created by hand. Paste commands from `pt_script_commands.txt` one device at a time. Some IOS commands are not implemented in every Packet Tracer version, and module slots differ from real hardware. Treat the file as a checklist, not a script runner.

**GitHub Pages.** In the repository, open Settings -> Pages -> Build and deployment -> Source and select "GitHub Actions". Push to `main`. The workflow in `.github/workflows/pages.yml` publishes `site/` and the site is served at https://MT25MB.github.io/TraceToPT/. If the first deploy does not start, check that Pages is enabled for the repository and that the workflow has completed.

## Tests

All tests are deterministic: a fake command runner returns canned subprocess
output, so the suite never touches a live network.

```bash
python -m pytest
```

## License

MIT. See [LICENSE](LICENSE).
