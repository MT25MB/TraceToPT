# Example artifacts

These files were generated **offline** from canned command output in
`tests/conftest.py`, using a fixed `generated_at` timestamp so they are
reproducible. They represent a fictional lab host `lab-host` at
`192.168.1.10/24`, a default gateway at `192.168.1.1`, two other ARP neighbours
and a bounded traceroute to `8.8.8.8`. No live network was contacted.

| File | Description |
| --- | --- |
| `discovery.example.json` | Raw discovery observations |
| `topology.example.json` | Confidence-scored graph with `pt_mapping` |
| `validation.example.json` | Checks, discrepancies and bounded ICMP results |
| `report.example.md` | Markdown report with the validation section |
| `ios_configs.example.cfg` | All generated IOS snippets concatenated |
| `pt_wiring_manifest.example.json` | Packet Tracer devices, ports and cables |
| `pt_script_commands.example.txt` | Annotated placement/cabling/CLI instructions |
| `refined_topology.example.json` | Rule-based proposals under `inferred` blocks |
| `refinement_report.example.md` | Readable summary of those proposals |

To view the example interactively, copy `topology.example.json` to
`web/topology.json` and open `web/topology_viewer.html` in a browser, or use
the viewer's **Load topology.json** file picker directly.

To produce equivalent artifacts from a real host, run:

```bash
python -m tracetopt all --out-dir my_lab
```

Remember that these outputs are planning hypotheses, not verified inventories.
