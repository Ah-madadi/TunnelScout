"""Module entrypoint for `python -m tunnelscout`."""

import sys

from tunnelscout.app import main

if __name__ == "__main__":
    sys.exit(main())
