"""Entry point used by the frozen Windows GUI executable."""

import sys

from tracetopt.gui import main

if __name__ == "__main__":
    sys.exit(main())
