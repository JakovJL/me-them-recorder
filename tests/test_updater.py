from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

import updater


def release_info(payload: bytes, version: str = "0.1.0-alpha.60") -> updater.ReleaseInfo:
    return updater.ReleaseInfo(
        version=version,
        parsed_version=updater.parse_version(version),
        notes="notes",
        published_at="2026-07-22T10:00:00Z",
        html_url=f"https://github.com/example/releases/tag/v{version}",
        download_url=f"https://github.com/example/releases/download/v{version}/setup.exe",
        checksum_url="",
        size=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )


class FakeResponse:
    def __init__(self, data: bytes, status: int = 200, fail_after_first: bool = False):
        self.stream = io.BytesIO(data)
        self.status = status
        self.fail_after_first = fail_after_first
        self.reads = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size: int = -1) -> bytes:
        self.reads += 1
        if self.fail_after_first and self.reads > 1:
            raise URLError("interrupted")
        if self.fail_after_first:
            return self.stream.read(2)
        return self.stream.read(size)

    def getcode(self) -> int:
        return self.status

    def geturl(self) -> str:
        return "https://objects.githubusercontent.com/asset"


def release_payload(version: str, *, prerelease: bool, digest: str = "a" * 64) -> dict:
    filename = f"MeThemRecorder-{version}-Setup.exe"
    return {
        "tag_name": f"v{version}",
        "draft": False,
        "prerelease": prerelease,
        "body": "notes",
        "published_at": "2026-07-22T10:00:00Z",
        "html_url": f"https://github.com/example/releases/tag/v{version}",
        "assets": [{
            "name": filename,
            "browser_download_url": f"https://github.com/example/{filename}",
            "size": 10,
            "digest": f"sha256:{digest}",
        }],
    }


def test_version_order_handles_alpha_and_stable():
    assert updater.parse_version("0.1.0-alpha") == updater.parse_version("v0.1.0-alpha.1")
    assert updater.parse_version("0.1.0-alpha.59") < updater.parse_version("0.1.0-alpha.60")
    assert updater.parse_version("0.1.0-alpha.999") < updater.parse_version("0.1.0")
    with pytest.raises(ValueError):
        updater.parse_version("0.1")


def test_alpha_build_selects_newest_alpha_or_stable():
    alpha = release_payload("0.1.0-alpha.60", prerelease=True)
    stable = release_payload("0.1.0", prerelease=False)
    selected = updater.select_release([alpha, stable], "0.1.0-alpha.59")
    assert selected is not None
    assert selected[0]["tag_name"] == "v0.1.0"


def test_stable_build_ignores_prereleases_and_requires_exact_asset():
    preview = release_payload("0.2.0-alpha.2", prerelease=True)
    stable = release_payload("0.1.1", prerelease=False)
    preview["assets"][0]["name"] = "wrong.exe"
    selected = updater.select_release([preview, stable], "0.1.0")
    assert selected is not None
    assert selected[0]["tag_name"] == "v0.1.1"


def test_automatic_check_is_due_once_per_day():
    assert updater.automatic_check_due(0, 100)
    assert not updater.automatic_check_due(100, 100 + 86399)
    assert updater.automatic_check_due(100, 100 + 86400)


def test_fetch_rejects_invalid_github_json(monkeypatch):
    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: FakeResponse(b"not json"))

    with pytest.raises(updater.UpdateError) as exc:
        updater.fetch_latest_release("0.1.0-alpha.59")

    assert exc.value.message_key == "error.updateInvalidResponse"


def test_fetch_uses_checksum_asset_when_digest_is_absent(monkeypatch):
    payload = release_payload("0.1.0-alpha.60", prerelease=True, digest="")
    setup = payload["assets"][0]
    setup["digest"] = None
    payload["assets"].append({
        "name": "SHA256SUMS.txt",
        "browser_download_url": "https://github.com/example/checksum",
        "size": 100,
        "digest": None,
    })
    expected = "b" * 64
    responses = [
        FakeResponse(json.dumps([payload]).encode("utf-8")),
        FakeResponse(f"{expected}  {setup['name']}\n".encode("utf-8")),
    ]
    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: responses.pop(0))

    release = updater.fetch_latest_release("0.1.0-alpha.59")

    assert release is not None
    assert release.sha256 == expected


def test_download_new_file_and_report_progress(monkeypatch, tmp_path):
    payload = b"complete installer"
    info = release_info(payload)
    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: FakeResponse(payload))
    progress = []

    target = updater.download_release(info, Event(), lambda a, b: progress.append((a, b)), tmp_path)

    assert target.read_bytes() == payload
    assert progress[-1] == (len(payload), len(payload))
    assert not target.with_suffix(".exe.part").exists()


def test_download_resumes_partial_file(monkeypatch, tmp_path):
    payload = b"resume this download"
    info = release_info(payload)
    partial = tmp_path / f"{info.filename}.part"
    partial.write_bytes(payload[:7])
    requests = []

    def fake_open(request, **_kwargs):
        requests.append(request)
        return FakeResponse(payload[7:], status=206)

    monkeypatch.setattr(updater, "_open", fake_open)
    target = updater.download_release(info, Event(), directory=tmp_path)

    assert target.read_bytes() == payload
    assert requests[0].get_header("Range") == "bytes=7-"


def test_cancel_removes_partial_download(monkeypatch, tmp_path):
    payload = b"cancel me"
    info = release_info(payload)
    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: FakeResponse(payload))
    cancel = Event()
    cancel.set()

    with pytest.raises(updater.DownloadCancelled):
        updater.download_release(info, cancel, directory=tmp_path)

    assert not (tmp_path / f"{info.filename}.part").exists()


def test_network_failure_keeps_partial_for_resume(monkeypatch, tmp_path):
    payload = b"network interruption"
    info = release_info(payload)
    monkeypatch.setattr(
        updater,
        "_open",
        lambda *_a, **_k: FakeResponse(payload, fail_after_first=True),
    )

    with pytest.raises(updater.UpdateError, match="interrupted") as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateDownload"
    assert (tmp_path / f"{info.filename}.part").read_bytes() == payload[:2]


@pytest.mark.parametrize(
    ("response_error", "message_key"),
    [
        (
            HTTPError(
                "https://example.test/setup.exe", 403, "rate limited", {}, None
            ),
            "error.updateRateLimit",
        ),
        (
            HTTPError("https://example.test/setup.exe", 404, "not found", {}, None),
            "error.updateDownload",
        ),
        (URLError("connection reset"), "error.updateDownload"),
    ],
)
def test_terminal_download_errors_remove_partial_files(
    monkeypatch, tmp_path, response_error, message_key
):
    payload = b"download payload"
    info = release_info(payload)

    class ErrorResponse(FakeResponse):
        def __enter__(self):
            raise response_error

    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: ErrorResponse(b""))

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == message_key
    assert not (tmp_path / f"{info.filename}.part").exists()


def test_size_mismatch_removes_partial_file(monkeypatch, tmp_path):
    info = release_info(b"expected size")
    monkeypatch.setattr(
        updater,
        "_open",
        lambda *_a, **_k: FakeResponse(b"x" * (info.size + 1)),
    )

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateSizeMismatch"
    assert not (tmp_path / f"{info.filename}.part").exists()


def test_insecure_redirect_removes_partial_file(monkeypatch, tmp_path):
    info = release_info(b"expected")

    class InsecureResponse(FakeResponse):
        def geturl(self):
            return "http://example.test/setup.exe"

    monkeypatch.setattr(
        updater, "_open", lambda *_a, **_k: InsecureResponse(b"")
    )

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateInsecureUrl"
    assert not (tmp_path / f"{info.filename}.part").exists()


def test_insecure_download_url_removes_partial_file(monkeypatch, tmp_path):
    info = release_info(b"expected")
    partial = tmp_path / f"{info.filename}.part"
    partial.write_bytes(b"stale partial")

    def reject_request(*_args, **_kwargs):
        raise updater.UpdateError("error.updateInsecureUrl", "http://example.test")

    monkeypatch.setattr(updater, "_request", reject_request)

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateInsecureUrl"
    assert not partial.exists()


def test_checksum_mismatch_deletes_completed_partial(monkeypatch, tmp_path):
    payload = b"expected"
    info = release_info(payload)
    monkeypatch.setattr(updater, "_open", lambda *_a, **_k: FakeResponse(b"tampered"))

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateChecksumMismatch"
    assert not (tmp_path / f"{info.filename}.part").exists()


def test_download_rejects_insufficient_space_removes_partial(monkeypatch, tmp_path):
    info = release_info(b"large enough")
    partial = tmp_path / f"{info.filename}.part"
    partial.write_bytes(b"stale partial")
    monkeypatch.setattr(
        updater.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0)
    )

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateNoSpace"
    assert not partial.exists()


def test_download_rejects_insufficient_space(monkeypatch, tmp_path):
    info = release_info(b"large enough")
    monkeypatch.setattr(updater.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))

    with pytest.raises(updater.UpdateError) as exc:
        updater.download_release(info, Event(), directory=tmp_path)

    assert exc.value.message_key == "error.updateNoSpace"


def test_cleanup_removes_only_versions_not_newer_than_current(tmp_path):
    old = tmp_path / "MeThemRecorder-0.1.0-alpha.59-Setup.exe"
    current = tmp_path / "MeThemRecorder-0.1.0-alpha.60-Setup.exe.part"
    future = tmp_path / "MeThemRecorder-0.1.0-alpha.61-Setup.exe.part"
    unrelated = tmp_path / "keep.txt"
    for path in (old, current, future, unrelated):
        path.write_bytes(b"x")

    updater.cleanup_old_downloads("0.1.0-alpha.60", tmp_path)

    assert not old.exists()
    assert not current.exists()
    assert future.exists()
    assert unrelated.exists()
