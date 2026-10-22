"""Earliest checkpoint for diagnosing frozen-runtime startup failures."""
from __future__ import annotations

import os
import sys


# Shiboken inspects six.moves when the Win32 tray imports queue. This virtual
# module has no file of its own; in a frozen process its repr can raise before
# inspect reports unavailable source. Point it at its implementing module so
# source inspection fails normally without changing imports or DLL load order.
if sys.platform == "win32":
    import six
    import six.moves

    if not getattr(six.moves, "__file__", None):
        six.moves.__file__ = six.__file__


if "--release-smoke-test" in sys.argv:
    data_dir = os.environ.get("ME_THEM_DATA_DIR")
    if data_dir:
        os.makedirs(data_dir, exist_ok=True)
        checkpoint = os.path.join(data_dir, "release-smoke-bootstrap.txt")
        with open(checkpoint, "w", encoding="utf-8") as handle:
            handle.write("PYINSTALLER_RUNTIME_HOOK\n")
            handle.write("ARGV=" + repr(sys.argv) + "\n")
