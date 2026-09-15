"""Loopback HTTP server for source-audio playback.

WebView2/Chromium refuses ``file://`` media on the page's HTTP origin (which
is how pywebview serves ``frontend/dist``), so the right-sidebar player
streams tracks through this server instead. It binds 127.0.0.1 on a random
port, requires a per-process token in the path, serves only files from the
recordings directory with an allowed suffix, and answers Range requests so
seeking is instant.
"""
from __future__ import annotations

import hmac
import secrets
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import quote, unquote, urlsplit

from audio.io import SOURCE_AUDIO_SUFFIXES
from config import RECORDINGS_DIR

_CONTENT_TYPES = {
    ".flac": "audio/flac",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}
_CHUNK_BYTES = 256 * 1024


def _parse_range(value: str, size: int) -> tuple[int, int] | None:
    """Parse a single ``bytes=`` range into an inclusive (start, end) pair.

    Returns None when the range is malformed or unsatisfiable; multi-range
    requests collapse to their first range (players never need more).
    """
    if not value.startswith("bytes=") or size <= 0:
        return None
    spec = value[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    first, last = spec.split("-", 1)
    try:
        if first:
            start = int(first)
            end = int(last) if last else size - 1
        elif last:
            length = int(last)
            start = max(0, size - length)
            end = size - 1
        else:
            return None
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        return None
    return start, min(end, size - 1)


class _MediaRequestHandler(BaseHTTPRequestHandler):
    server_version = "MeThemMedia/1.0"

    def __init__(self, *args, root: Path, token: str, **kwargs) -> None:
        self._root = Path(root)
        self._token = token
        super().__init__(*args, **kwargs)

    def log_message(self, *args) -> None:  # noqa: ARG002 - keep the log quiet
        pass

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._serve(head_only=True)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._serve(head_only=False)

    def _resolve(self) -> Path | None:
        parts = urlsplit(self.path).path.strip("/").split("/")
        if len(parts) != 2:
            return None
        token, name = unquote(parts[0]), unquote(parts[1])
        # Bytes comparison: compare_digest rejects non-ASCII str inputs, and
        # the path segment is attacker-controlled (loopback) bytes.
        if not hmac.compare_digest(token.encode(), self._token.encode()):
            return None
        # A bare filename only: blocks separators and traversal before the
        # root check below (which also catches symlinks pointing outside).
        if not name or Path(name).name != name:
            return None
        if Path(name).suffix.lower() not in SOURCE_AUDIO_SUFFIXES:
            return None
        try:
            resolved = (self._root / name).resolve(strict=True)
            resolved.relative_to(self._root.resolve())
        except (OSError, ValueError):
            return None
        return resolved if resolved.is_file() else None

    def _serve(self, *, head_only: bool) -> None:
        target = self._resolve()
        if target is None:
            self.send_error(404)
            return
        try:
            size = target.stat().st_size
        except OSError:
            self.send_error(404)
            return
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range")
        if range_header:
            parsed = _parse_range(range_header, size)
            if parsed is None:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            start, end = parsed
            status = 206
        length = end - start + 1 if size else 0
        self.send_response(status)
        self.send_header(
            "Content-Type",
            _CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"),
        )
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if head_only or not length:
            return
        remaining = length
        with target.open("rb") as source:
            source.seek(start)
            while remaining > 0:
                chunk = source.read(min(_CHUNK_BYTES, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)


class MediaServer:
    """A token-guarded loopback server rooted at one recordings directory."""

    def __init__(self, directory: Path = RECORDINGS_DIR) -> None:
        self.directory = Path(directory)
        self.token = secrets.token_urlsafe(18)
        handler = partial(
            _MediaRequestHandler, root=self.directory, token=self.token
        )
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self._thread = Thread(
            target=self._httpd.serve_forever, name="media-server", daemon=True
        )
        self._thread.start()

    def url_for(self, path: Path | str) -> str:
        return (
            f"http://127.0.0.1:{self.port}/{self.token}/"
            f"{quote(Path(path).name)}"
        )

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


_lock = Lock()
_server: MediaServer | None = None


def url_for(path: Path | str, directory: Path = RECORDINGS_DIR) -> str:
    """Return a playable loopback URL for one source-audio file.

    The server starts lazily on first use and lives for the process lifetime.
    """
    global _server
    with _lock:
        if _server is None:
            _server = MediaServer(directory)
        return _server.url_for(path)
