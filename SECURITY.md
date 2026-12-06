# Security policy

## Authorized networks only

TraceToPT is a network inspection tool. Run it only on a host and network you
own, or where you have written permission from the owner. Discovery reads local
interfaces, the routing table, and the ARP cache. Validation and traceroute send
a bounded number of ICMP or UDP probes to observed addresses. These probes are
active traffic even though the tool never changes device configuration.

Do not point TraceToPT at networks you do not control. Do not use it to map a
third party's infrastructure. A Packet Tracer lab or an isolated test subnet is
the safest place to try a new configuration.

## Supported versions

Security fixes apply to the latest released version. Older tags receive fixes
only when a report cannot be reproduced on current `main`.

## Reporting a vulnerability

Use GitHub private vulnerability reporting:

<https://github.com/MT25MB/TraceToPT/security/advisories/new>

Do not open a public issue for a security problem.

Include the version, the command you ran, the affected file, and a short proof
of concept. If the report involves a live network, state your authorization to
test it. You should get an acknowledgement within seven days. Fixes are
released after a regression test is in place.

## Scope

In scope: command injection, unsafe file writes, secret exposure, malformed
topology or OUI input that crashes the CLI, and unsafe LLM endpoint handling.

Out of scope: findings that require the operator to pass a hostile `--out-dir`
or `--topology` path on their own machine, limitations of passive discovery
documented in the README, and Packet Tracer simulation fidelity. Packet Tracer
files are planning text; the simulator does not implement all IOS commands.
