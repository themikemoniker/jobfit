"""python -m jobfit entry point (used by the CLI's macOS dyld re-exec)."""

import sys

from jobfit.cli import main

if __name__ == "__main__":
    sys.exit(main())
