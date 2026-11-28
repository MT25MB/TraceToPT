# TraceToPT discovery report

Generated: `2026-01-01T00:00:00+00:00`  
Schema: `1.0`

## Summary

- Nodes: **7**  
- Links: **5**  
- Inferred gateways: **1**  
- Average node confidence: **0.79**

Observing host: `lab-host` on `linux` (Python 3.11.9).

## Method and limits

TraceToPT read local IPv4 interfaces, the routing table, the ARP/neighbour cache and a bounded traceroute. It did **not** sniff promiscuous traffic, query SNMP, or read CDP/LLDP. ARP reveals only same-subnet layer-2 neighbours; traceroute IPs may represent load balancers, tunnels or filtered paths; NAT and firewalls can hide or falsify hops. MAC OUI lookups identify a vendor allocation, not a device model or role.

## Nodes

| Node | Role | Addresses | MAC | OUI vendor | PT model | Confidence |
| --- | --- | --- | --- | --- | --- | --- |
| hop 10.0.0.1 | l3_hop | 10.0.0.1 | - | - | 2911 | low (0.55) |
| next-hop 192.168.1.254 | route_next_hop | 192.168.1.254 | - | - | 2911 | medium (0.70) |
| hop 8.8.8.8 | l3_hop | 8.8.8.8 | - | - | 2911 | medium (0.60) |
| lab-host (local host) | host | 127.0.0.1/8, 192.168.1.10/24 | 00:0c:29:aa:bb:cc | VMware | PC-PT | high (1.00) |
| neighbor 192.168.1.50 | l2_neighbor | 192.168.1.50 | 00:1a:4b:44:55:66 | Apple | PC-PT | medium (0.82) |
| gateway 192.168.1.1 | gateway | 192.168.1.1 | 00:1b:21:11:22:33 | Cisco Systems | 2911 | high (0.99) |
| neighbor 192.168.1.254 | l2_neighbor | 192.168.1.254 | 00:1e:13:aa:bb:cc | Cisco Systems | 2911 | high (0.85) |

## Links

| Link | From | To | Type | Evidence | Confidence |
| --- | --- | --- | --- | --- | --- |
| link_node_ip_10_0_0_1__node_mac_001b21112233 | node_ip_10_0_0_1 | node_mac_001b21112233 | l3 | traceroute:8.8.8.8:ttl1->2 | medium (0.65) |
| link_node_ip_192_168_1_254__node_local | node_ip_192_168_1_254 | node_local | l3 | route:10.10.10.0/24 | medium (0.70) |
| link_node_local__node_mac_001a4b445566 | node_local | node_mac_001a4b445566 | ethernet | arp | medium (0.80) |
| link_node_local__node_mac_001b21112233 | node_local | node_mac_001b21112233 | ethernet | arp, route:default | high (0.94) |
| link_node_local__node_mac_001e13aabbcc | node_local | node_mac_001e13aabbcc | ethernet | arp | medium (0.80) |

## Observed routes

| Destination | Via | Device | Metric |
| --- | --- | --- | --- |
| 0.0.0.0/0 | 192.168.1.1 | eth0 | 100 |
| 192.168.1.0/24 | - | eth0 | 0 |
| 10.10.10.0/24 | 192.168.1.254 | eth0 | 0 |

## Confidence interpretation

- **high (>= 0.85)**: directly observed or strongly corroborated.
- **medium (0.60-0.84)**: observed by one reliable method or weakly corroborated.
- **low (< 0.60)**: inferred; verify before relying on it.

## Warnings and limitations

- Traceroute to 8.8.8.8 had 1 unnumbered hop(s); ICMP filtering or load balancing may hide intermediate routers.

- Cisco Packet Tracer is a simulator. Generated IOS snippets must be reviewed and pasted manually; the wiring manifest is a planning artifact, not an importable Packet Tracer file. Simulated IOS behaviour does not reproduce real hardware exactly.

## Validation

| Check | Status | Detail |
| --- | --- | --- |
| schema | pass | topology structure is valid |
| graph_links | pass | 5 link(s) checked; 0 dangling endpoint(s) |
| graph_self_loops | pass | 0 self-loop(s) |
| route_next_hops | pass | 0 route next hop(s) absent from the graph |
| route_devices | pass | 0 route device(s) absent from observed interfaces |
| default_gateway | pass | default route via 192.168.1.1; gateway node present |
| traceroute_continuity | pass | 0 traceroute hop(s) not represented as nodes |
| reachability | warn | 5 address(es) probed; 1 unreachable |

Discrepancies: **1**

- `reachability_failed`: 10.0.0.1 did not answer a bounded ICMP probe (1 packets transmitted, 0 received, 100% packet loss) (confidence low)

## Suggested next steps

1. Open `topology_viewer.html` and load `topology.json`.
2. Compare inferred links with physical cabling and LLDP/CDP output.
3. Review the IOS snippets before pasting them into Packet Tracer.
4. Adjust device models and port names in Packet Tracer to match your lab.
