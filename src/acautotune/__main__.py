"""Allow the package to be run with `python -m acautotune`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
