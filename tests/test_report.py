from __future__ import annotations

from tracetopt.report import render_report


def test_report_contains_required_sections(topology):
    report = render_report(topology)
    assert "# TraceToPT discovery report" in report
    assert "## Summary" in report
    assert "## Method and limits" in report
    assert "## Nodes" in report
    assert "## Links" in report
    assert "## Observed routes" in report
    assert "## Confidence interpretation" in report
    assert "## Warnings and limitations" in report
    assert "## Suggested next steps" in report
    assert "Passive" not in report or "ARP reveals only same-subnet" in report


def test_report_includes_node_and_link_rows(topology):
    report = render_report(topology)
    assert "node_local" in report or "lab-host (local host)" in report
    assert "192.168.1.1" in report
    assert "high (" in report
    assert "low (" in report


def test_report_includes_validation_when_supplied(topology):
    validation = {
        "checks": [{"name": "schema", "status": "pass", "detail": "valid"}],
        "discrepancies": [
            {"kind": "reachability_failed", "detail": "10.0.0.1 did not answer", "confidence": "low"}
        ],
    }
    report = render_report(topology, validation)
    assert "## Validation" in report
    assert "reachability_failed" in report
    assert "Discrepancies: **1**" in report
