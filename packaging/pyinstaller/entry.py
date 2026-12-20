"""PyInstaller bundle entrypoint for TunnelScout v2."""

import sys

from tunnelscout.app import main

if __name__ == "__main__":
    sys.exit(main())
