# TraceToPT refinement report

- Mode: **rules**
- Model: `none`
- LLM proposals applied: **0**
- Raw topology SHA-256: `3684f01e11e0e4067c30f8580f48f922ed539bb551f563ba62e095d7d9559a4f`

All values listed below are inferred proposals. Raw telemetry and original topology fields were preserved.

## Nodes

### hop 10.0.0.1
- `pt_model` = 2911 (source: rules, confidence: 0.55)
- `ios_comment` = ! REVIEW: low-confidence inference (0.55); verify with CDP/LLDP or a physical trace
! REVIEW: hop identity was inferred, not inventoried; confirm the device and interface
! REVIEW: no OUI vendor matched; device model is a placeholder (source: rules, confidence: 0.55)
- `canvas_position` = x=480, y=600, tier=3 (source: rules, confidence: 0.75)

### hop 8.8.8.8
- `pt_model` = 2911 (source: rules, confidence: 0.6)
- `ios_comment` = ! REVIEW: hop identity was inferred, not inventoried; confirm the device and interface
! REVIEW: no OUI vendor matched; device model is a placeholder (source: rules, confidence: 0.6)
- `canvas_position` = x=720, y=600, tier=3 (source: rules, confidence: 0.75)

### neighbor 192.168.1.50
- `pt_model` = PC-PT (source: rules, confidence: 0.82)
- `ios_comment` = ! VERIFY: starter configuration; review addresses and interface numbers (source: rules, confidence: 0.82)
- `canvas_position` = x=480, y=280, tier=1 (source: rules, confidence: 0.75)

### neighbor 192.168.1.254
- `pt_model` = 2960-24TT (source: rules, confidence: 0.85)
- `ios_comment` = ! VERIFY: starter configuration; review addresses and interface numbers (source: rules, confidence: 0.85)
- `canvas_position` = x=720, y=280, tier=1 (source: rules, confidence: 0.75)

## Links

- `link_node_ip_10_0_0_1__node_mac_001b21112233`: Serial DCE (source: rules, confidence: 0.65)
- `link_node_local__node_mac_001a4b445566`: Copper Crossover (source: rules, confidence: 0.8)
- `link_node_local__node_mac_001e13aabbcc`: Copper Straight-Through (source: rules, confidence: 0.82)

## Warnings

- No LLM endpoint configured; deterministic rules used
