"""Entry point used by the frozen Windows executable."""

import sys

from tracetopt.cli import main

if __name__ == "__main__":
    sys.exit(main())
