"""Run the real viewer scripts under Node with a minimal DOM mock.

The harnesses execute the inline JavaScript from ``web/topology_viewer.html``
and ``site/app.js`` against ``examples/sample_topology.json``. They need
Node.js; without it the tests are skipped. No browser or network is used.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "web" / "topology_viewer.html"
SITE_APP = ROOT / "site" / "app.js"
SAMPLE = ROOT / "examples" / "sample_topology.json"
HERE = Path(__file__).resolve().parent
DOM_MOCK = HERE / "dom_mock.js"
VIEWER_HARNESS = HERE / "viewer_harness.js"
SITE_HARNESS = HERE / "site_harness.js"

EXPECTED_CHECKS = [
    "loads sample",
    "restores canvas_position",
    "applies coordinate file",
    "coordinate file needs topology",
    "rejects manifest",
    "rejects garbage",
    "rejects node without id",
    "rejects duplicate node id",
    "skips links with unknown endpoints",
    "shapes match device types",
    "fit view shows all nodes",
    "wheel zooms the view",
    "background drag pans",
    "detail is descriptive",
    "selection works with NodeList-like children",
    "drags node with grid snapping",
    "arrow key moves node",
    "fit view sets viewBox",
    "exports coordinates",
    "search dims non-matching nodes",
    "selects node and renders details",
]

SITE_CHECKS = [
    "site loads sample",
    "site restores canvas_position",
    "site rejects node without id",
    "site rejects duplicate node id",
    "site skips links with unknown endpoints",
    "site shapes match device types",
    "site detail is descriptive",
    "site drags node with grid snapping",
    "site selects node and renders details",
    "site exports topology with canvas_position",
]


def _viewer_script() -> str:
    html = VIEWER.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert scripts, "no inline viewer script found"
    return scripts[-1]


def _node() -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return node


def _run(tmp_path_factory, script: str, harness: Path) -> dict[str, str]:
    node = _node()
    sample = SAMPLE.read_text(encoding="utf-8")
    source = (
        DOM_MOCK.read_text(encoding="utf-8")
        + "\nconst SAMPLE = "
        + sample
        + ";\n"
        + script
        + "\n"
        + harness.read_text(encoding="utf-8")
    )
    path = tmp_path_factory.mktemp("js") / (harness.stem + ".js")
    path.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [node, str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def viewer_results(tmp_path_factory):
    return _run(tmp_path_factory, _viewer_script(), VIEWER_HARNESS)


@pytest.fixture(scope="module")
def site_results(tmp_path_factory):
    return _run(tmp_path_factory, SITE_APP.read_text(encoding="utf-8"), SITE_HARNESS)


@pytest.mark.parametrize("name", EXPECTED_CHECKS)
def test_viewer_behaviour(name, viewer_results):
    assert viewer_results[name] == "pass"


@pytest.mark.parametrize("name", SITE_CHECKS)
def test_site_behaviour(name, site_results):
    assert site_results[name] == "pass"


def test_viewer_harness_covers_every_expected_check(viewer_results):
    assert set(viewer_results) == set(EXPECTED_CHECKS)


def test_site_harness_covers_every_expected_check(site_results):
    assert set(site_results) == set(SITE_CHECKS)
