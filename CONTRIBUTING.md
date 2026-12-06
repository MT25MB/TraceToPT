# Contributing

TraceToPT is a small standard-library Python package. Keep changes focused and
cover them with tests.

## Setup

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

The tests use a fake command runner. They do not touch a live network. Do not
add tests that call `ping`, `traceroute`, `ip`, or `arp` on the host.

## Local CLI checks

Run live discovery only on a host and network you own, or where you have
written permission. For a CLI check that sends no probes, use `--offline` and
`--skip-trace`. Write output to a temporary directory outside the checkout so
scan artifacts are never committed. The files under `examples/` are canned
data and are safe to load.

```bash
python -m tracetopt export \
  --topology examples/topology.example.json \
  --validation examples/validation.example.json \
  --out-dir <temporary-directory>
python -m tracetopt all --out-dir <temporary-directory> --offline --skip-trace --no-llm
```

Packet Tracer work stays in the planning files. There is no supported import
API. Do not add GUI automation or IPC control to the default pipeline.
Simulated IOS is a subset of real IOS, so check generated snippets as text.

## Code style

- Target Python 3.10 and newer.
- Use `ruff check .` before opening a pull request.
- Keep new modules under `src/tracetopt/`. Discovery, validation, and exporters
  stay separate.
- Add exporters under `src/tracetopt/exporters/` and register them there. Do not
  add format-specific writes to the CLI runner.
- Write plain comments. Describe why a check or fallback exists, not what the
  next line does.

## Tests

Add a failing test before changing behavior. Test both the success path and the
case where a command or endpoint is unavailable. Mock subprocess output through
`FakeRunner` in `tests/conftest.py`.

Run the full suite before submitting:

```bash
python -m ruff check .
python -m pytest
```

## Pull requests

One change per pull request. Describe what changed and which tests prove it.
If you change the topology schema, say so explicitly and update the examples
and tests in the same pull request.

## Releases

Maintainers build releases by pushing a `v*` tag. The release workflow builds
the wheel and source distribution and attaches both to the GitHub release.
