"""Run the real topology viewer script under Node with a minimal DOM mock.

The harness executes the inline JavaScript from ``web/topology_viewer.html``
against ``examples/sample_topology.json``. It needs Node.js; without it the
tests are skipped. No browser or network is used.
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
SAMPLE = ROOT / "examples" / "sample_topology.json"
HARNESS = Path(__file__).resolve().parent / "viewer_harness.js"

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


def _viewer_script() -> str:
    html = VIEWER.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert scripts, "no inline viewer script found"
    return scripts[-1]


@pytest.fixture(scope="module")
def viewer_results(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    template = HARNESS.read_text(encoding="utf-8")
    source = template.replace("__SAMPLE_JSON__", json.dumps(sample)).replace(
        "__VIEWER_SCRIPT__", _viewer_script()
    )
    path = tmp_path_factory.mktemp("viewer") / "harness.js"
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


@pytest.mark.parametrize("name", EXPECTED_CHECKS)
def test_viewer_behaviour(name, viewer_results):
    assert viewer_results[name] == "pass"


def test_viewer_harness_covers_every_expected_check(viewer_results):
    assert set(viewer_results) == set(EXPECTED_CHECKS)
