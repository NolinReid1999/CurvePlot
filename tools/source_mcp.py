"""Run the MCP server from this source checkout, including its child worker."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    source = str(Path(__file__).resolve().parents[1] / "src")
    sys.path.insert(0, source)
    inherited = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join([source, inherited]) if inherited else source
    from tailor.ai.mcp_server import main

    main()
