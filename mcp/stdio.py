"""cwd-independent launcher for the MCP stdio server.

Assistant clients spawn our server as a child process from *their* current
working directory, so ``python -m mcp`` fails there: the ``mcp`` package is
only importable when the app root is on ``sys.path``. Running this file as a
script guarantees the app root (its parent directory) is first on
``sys.path``, no matter where the client was started from:

``python <app-root>/mcp/stdio.py``
"""
from __future__ import annotations

import sys
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent.parent
if str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))

from mcp.__main__ import main  # noqa: E402  (import after sys.path setup)

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
