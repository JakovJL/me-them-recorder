"""Earliest checkpoint for diagnosing frozen-runtime startup failures."""
from __future__ import annotations

import os
import sys


if "--release-smoke-test" in sys.argv:
    data_dir = os.environ.get("ME_THEM_DATA_DIR")
    if data_dir:
        os.makedirs(data_dir, exist_ok=True)
        checkpoint = os.path.join(data_dir, "release-smoke-bootstrap.txt")
        with open(checkpoint, "w", encoding="utf-8") as handle:
            handle.write("PYINSTALLER_RUNTIME_HOOK\n")
            handle.write("ARGV=" + repr(sys.argv) + "\n")
