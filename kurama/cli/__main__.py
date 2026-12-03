"""Enable `python -m kurama.cli` execution cleanly."""

from __future__ import annotations

import sys

from .main import cli_main

if __name__ == "__main__":
    sys.exit(cli_main())
