from __future__ import annotations

import http.client
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from audio.media_server import MediaServer


@pytest.fixture()
def server(tmp_path):
    root = tmp_path / "recordings"
    root.mkdir()
    (root / "m_me.wav").write_bytes(b"RIFF" + b"\x00" * 60)
    (root / "m_me.opus").write_bytes(b"OggS" + b"\x01" * 40)
    instance = MediaServer(root)
    yield instance
    instance.stop()


def _get(server, path: str, headers: dict | None = None):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    connection.request("GET", path, headers=headers or {})
    response = connection.getresponse()
    body = response.read()
    response_headers = dict(response.getheaders())
    connection.close()
    return response.status, response_headers, body


def test_serves_a_track_with_correct_type(server):
    status, headers, body = _get(server, f"/{server.token}/m_me.wav")

    assert status == 200
    assert headers["Content-Type"] == "audio/wav"
    assert headers["Accept-Ranges"] == "bytes"
    assert headers["Content-Length"] == "64"
    assert body == b"RIFF" + b"\x00" * 60


def test_serves_opus_as_ogg(server):
    status, headers, _ = _get(server, f"/{server.token}/m_me.opus")

    assert status == 200
    assert headers["Content-Type"] == "audio/ogg"


def test_range_request_returns_partial_content(server):
    status, headers, body = _get(
        server, f"/{server.token}/m_me.wav", {"Range": "bytes=4-13"}
    )

    assert status == 206
    assert headers["Content-Range"] == "bytes 4-13/64"
    assert body == b"\x00" * 10


def test_open_ended_range_runs_to_the_end(server):
    status, headers, body = _get(
        server, f"/{server.token}/m_me.wav", {"Range": "bytes=60-"}
    )

    assert status == 206
    assert headers["Content-Range"] == "bytes 60-63/64"
    assert body == b"\x00" * 4


def test_invalid_range_is_unsatisfiable(server):
    status, headers, _ = _get(
        server, f"/{server.token}/m_me.wav", {"Range": "bytes=999-1000"}
    )

    assert status == 416
    assert headers["Content-Range"] == "bytes */64"


def test_rejects_unknown_token_and_missing_files(server):
    assert _get(server, "/bogus/m_me.wav")[0] == 404
    assert _get(server, f"/{server.token}/missing.wav")[0] == 404


def test_rejects_non_ascii_token_without_crashing(server):
    assert _get(server, "/%C3%A9/m_me.wav")[0] == 404


def test_rejects_traversal_outside_the_recordings_root(server, tmp_path):
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"secret")

    assert _get(server, f"/{server.token}/..%2Foutside.wav")[0] == 404
    assert _get(server, f"/{server.token}/%2E%2E/outside.wav")[0] == 404


def test_rejects_non_audio_suffix(server):
    (Path(server.directory) / "notes.txt").write_text("hi", encoding="utf-8")

    assert _get(server, f"/{server.token}/notes.txt")[0] == 404


def test_url_for_uses_the_token_and_quotes_the_name(server):
    url = server.url_for(Path(server.directory) / "m_me.opus")

    assert url == f"http://127.0.0.1:{server.port}/{server.token}/m_me.opus"


def test_module_url_for_starts_the_shared_server(tmp_path, monkeypatch):
    import audio.media_server as media_server

    monkeypatch.setattr(media_server, "_server", None)
    track = tmp_path / "shared.wav"
    track.write_bytes(b"RIFF" + b"\x00" * 4)
    try:
        url = media_server.url_for(track, directory=tmp_path)
        parts = urlsplit(url)
        connection = http.client.HTTPConnection(
            parts.hostname, parts.port, timeout=5
        )
        connection.request("GET", parts.path)
        response = connection.getresponse()
        body = response.read()
        connection.close()

        assert response.status == 200
        assert body == b"RIFF" + b"\x00" * 4
    finally:
        shared = media_server._server
        if shared is not None:
            shared.stop()
        monkeypatch.setattr(media_server, "_server", None)
