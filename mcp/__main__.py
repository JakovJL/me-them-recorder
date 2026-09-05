"""Entry point: ``python -m mcp`` (or the packaged MeThemRecorder-mcp.exe).

Newline-delimited JSON-RPC on stdin, one response line per request on
stdout. Notifications and blank lines produce no output; a malformed line
produces a single ``-32700`` parse-error response and the loop continues.
"""
from __future__ import annotations

import json
import sys

from mcp.queries import McpQueries
from mcp.server import handle_message


def main(stdin=None, stdout=None) -> int:
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    queries = McpQueries()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            # One bad request must never kill the stdio loop: an unexpected
            # error becomes a JSON-RPC internal-error response instead.
            try:
                response = handle_message(request, queries)
            except Exception:
                request_id = request.get("id") if isinstance(request, dict) else None
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32603, "message": "Internal error"},
                }
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
