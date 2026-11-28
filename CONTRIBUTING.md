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
