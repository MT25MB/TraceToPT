"""TraceToPT: passive network discovery to Packet Tracer topology export.

The package intentionally depends only on the Python standard library so it can
be installed and tested offline.  All live-network access is funnelled through
:class:`tracetopt.discovery.runner.CommandRunner`, which can be replaced with a
recording or fake runner in tests.
"""

from __future__ import annotations

__version__ = "0.3.1"

__all__ = ["__version__"]
