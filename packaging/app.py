"""Entry point for the packaged djay2serato.exe (the window; also used by the right-click menu)."""
import sys

from djay2serato.gui import cli

if __name__ == "__main__":
    sys.exit(cli())
