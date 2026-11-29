"""Run the command line from a checkout: PYTHONPATH=<agentic-config> python3 -P -s -m agentic_director COMMAND."""

import sys

from agentic_director.cli import main

if __name__ == "__main__":
    sys.exit(main())
