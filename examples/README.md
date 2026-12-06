# Example artifacts

These files were generated **offline** from canned command output in
`tests/conftest.py`, using a fixed `generated_at` timestamp so they are
reproducible. They represent a fictional lab host `lab-workstation` at
`192.0.2.10/24`, a default gateway at `192.0.2.1`, two other ARP neighbours
and a bounded traceroute to `198.51.100.10`. The addresses use the RFC 5737
documentation ranges and the MAC addresses are invented, so nothing here maps
to a real device. No live network was contacted.

`sample_topology.json` is the anonymized fixture used by the static site. It
is written by the same `build_topology` function as the other examples, and a
copy lives in `site/sample_topology.json` because the browser needs a file
inside the published folder.

| File | Description |
| --- | --- |
| `discovery.example.json` | Raw discovery observations |
| `topology.example.json` | Confidence-scored graph with `pt_mapping` |
| `validation.example.json` | Checks, discrepancies and bounded ICMP results |
| `topology_report.example.md` | Markdown report with the validation section |
| `ios_configs.example.cfg` | All generated IOS snippets concatenated |
| `pt_wiring_manifest.example.json` | Packet Tracer devices, ports and cables |
| `pt_script_commands.example.txt` | Annotated placement/cabling/CLI instructions |
| `refined_topology.example.json` | Rule-based proposals under `inferred` blocks |
| `refinement_report.example.md` | Readable summary of those proposals |
| `custom_exporter.py` | Runnable example of a third-party exporter adapter |

To view the example interactively, copy `topology.example.json` to
`web/topology.json` and open `web/topology_viewer.html` in a browser, or use
the viewer's **Load topology.json** file picker directly.

To produce equivalent artifacts from a real host, run:

```bash
python -m tracetopt all --out-dir my_lab
```

Remember that these outputs are planning hypotheses, not verified inventories.
