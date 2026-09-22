"""Secure, user-approved updates from the public GitHub Releases repository."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import ssl
from dataclasses import dataclass
from functools import total_ordering
from pathlib import Path
from threading import Event
from typing import Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from config import APP_VERSION, IS_FROZEN, UPDATE_REPOSITORY, UPDATES_DIR

log = logging.getLogger(__name__)

GITHUB_API_VERSION = "2026-03-10"
RELEASES_URL = (
    f"https://api.github.com/repos/{UPDATE_REPOSITORY}/releases?per_page=100"
)
CHECK_INTERVAL_SECONDS = 24 * 60 * 60
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
MAX_RELEASE_JSON_BYTES = 8 * 1024 * 1024
# How long the detached update waiter will sit on Wait-Process before it
# launches Setup anyway. Bounds a wedged/unclosable app so an update can
# never hang forever; comfortably longer than a clean pywebview shutdown.
LAUNCHER_WAIT_SECONDS = 60
_VERSION_RE = re.compile(
    r"^(?:v)?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)"
    r"(?:-alpha(?:\.(?P<alpha>\d+))?)?$"
)
_SETUP_RE = re.compile(
    r"^MeThemRecorder-(?P<version>\d+\.\d+\.\d+(?:-alpha(?:\.\d+)?)?)-Setup\.exe"
    r"(?:\.part)?$"
)


class UpdateError(RuntimeError):
    """Updater failure with a stable frontend localization key."""

    def __init__(self, message_key: str, detail: str = "") -> None:
        super().__init__(detail or message_key)
        self.message_key = message_key
        self.detail = detail


class DownloadCancelled(UpdateError):
    def __init__(self) -> None:
        super().__init__("error.updateCancelled")


class DownloadInterrupted(UpdateError):
    """A response-read interruption whose partial file is safe to resume."""

    def __init__(self, detail: str = "") -> None:
        super().__init__("error.updateDownload", detail)


@total_ordering
@dataclass(frozen=True, order=False)
class AppVersion:
    major: int
    minor: int
    patch: int
    alpha: int | None = None

    @property
    def is_prerelease(self) -> bool:
        return self.alpha is not None

    def _key(self) -> tuple[int, int, int, int, int]:
        # A stable build sorts after every alpha of the same base version.
        return (
            self.major,
            self.minor,
            self.patch,
            0 if self.is_prerelease else 1,
            self.alpha or 0,
        )

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, AppVersion):
            return NotImplemented
        return self._key() < other._key()

    def __eq__(self, other: object) -> bool:
        return isinstance(other, AppVersion) and self._key() == other._key()


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    parsed_version: AppVersion
    notes: str
    published_at: str
    html_url: str
    download_url: str
    checksum_url: str
    size: int
    sha256: str

    @property
    def filename(self) -> str:
        return f"MeThemRecorder-{self.version}-Setup.exe"

    def public_payload(self) -> dict:
        return {
            "available_version": self.version,
            "notes": self.notes,
            "published_at": self.published_at,
            "release_url": self.html_url,
            "size": self.size,
            "total_bytes": self.size,
        }


def parse_version(value: str) -> AppVersion:
    match = _VERSION_RE.fullmatch((value or "").strip())
    if not match:
        raise ValueError(f"Unsupported application version: {value!r}")
    alpha_text = match.group("alpha")
    has_alpha = "-alpha" in match.group(0)
    return AppVersion(
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
        (int(alpha_text) if alpha_text is not None else 1) if has_alpha else None,
    )


def automatic_check_due(last_check_at: float, now: float) -> bool:
    try:
        last = float(last_check_at)
    except (TypeError, ValueError):
        return True
    return last <= 0 or now - last >= CHECK_INTERVAL_SECONDS


def updates_supported() -> bool:
    return IS_FROZEN


def _request(url: str, *, range_start: int | None = None) -> Request:
    if not url.startswith("https://"):
        raise UpdateError("error.updateInsecureUrl", url)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"MeThemRecorder/{APP_VERSION}",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }
    if range_start is not None and range_start > 0:
        headers["Range"] = f"bytes={range_start}-"
    return Request(url, headers=headers)


def _open(request: Request, *, timeout: float = 30.0):
    return urlopen(request, timeout=timeout, context=ssl.create_default_context())


def _read_limited(response, limit: int) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("error.updateInvalidResponse", "response is too large")
    return data


def _asset_digest(asset: dict) -> str:
    digest = str(asset.get("digest") or "").strip().lower()
    if digest.startswith("sha256:"):
        digest = digest.removeprefix("sha256:")
    return digest if re.fullmatch(r"[0-9a-f]{64}", digest) else ""


def _asset_by_name(assets: Iterable[dict], name: str) -> dict | None:
    matches = [asset for asset in assets if asset.get("name") == name]
    return matches[0] if len(matches) == 1 else None


def select_release(
    releases: Iterable[dict], current_version: str = APP_VERSION
) -> tuple[dict, dict, dict | None, AppVersion] | None:
    current = parse_version(current_version)
    candidates: list[tuple[AppVersion, dict, dict, dict | None]] = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        try:
            parsed = parse_version(str(release.get("tag_name") or ""))
        except ValueError:
            continue
        if parsed <= current:
            continue
        if not current.is_prerelease and (
            parsed.is_prerelease or bool(release.get("prerelease"))
        ):
            continue
        version = str(release.get("tag_name") or "").removeprefix("v")
        assets = release.get("assets")
        if not isinstance(assets, list):
            continue
        setup = _asset_by_name(
            assets, f"MeThemRecorder-{version}-Setup.exe"
        )
        if setup is None:
            continue
        checksum = _asset_by_name(assets, "SHA256SUMS.txt")
        candidates.append((parsed, release, setup, checksum))
    if not candidates:
        return None
    parsed, release, setup, checksum = max(candidates, key=lambda item: item[0]._key())
    return release, setup, checksum, parsed


def _checksum_from_asset(checksum_asset: dict | None, filename: str) -> str:
    if checksum_asset is None:
        return ""
    url = str(checksum_asset.get("browser_download_url") or "")
    if not url:
        return ""
    try:
        with _open(_request(url), timeout=15.0) as response:
            text = _read_limited(response, 256 * 1024).decode("utf-8")
    except (OSError, UnicodeDecodeError, HTTPError, URLError) as exc:
        raise UpdateError("error.updateConnection", str(exc)) from exc
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        digest, listed_name = parts
        if listed_name.lstrip("*").strip() == filename and re.fullmatch(
            r"[0-9a-fA-F]{64}", digest
        ):
            return digest.lower()
    return ""


def fetch_latest_release(current_version: str = APP_VERSION) -> ReleaseInfo | None:
    try:
        with _open(_request(RELEASES_URL), timeout=15.0) as response:
            raw = _read_limited(response, MAX_RELEASE_JSON_BYTES)
        releases = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        key = "error.updateRateLimit" if exc.code in (403, 429) else "error.updateConnection"
        raise UpdateError(key, f"GitHub HTTP {exc.code}") from exc
    except (URLError, OSError) as exc:
        raise UpdateError("error.updateConnection", str(exc)) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("error.updateInvalidResponse", str(exc)) from exc
    if not isinstance(releases, list):
        raise UpdateError("error.updateInvalidResponse", "release list is not an array")
    selected = select_release(releases, current_version)
    if selected is None:
        return None
    release, setup, checksum, parsed = selected
    version = str(release["tag_name"]).removeprefix("v")
    filename = f"MeThemRecorder-{version}-Setup.exe"
    download_url = str(setup.get("browser_download_url") or "")
    html_url = str(release.get("html_url") or "")
    checksum_url = str((checksum or {}).get("browser_download_url") or "")
    size = setup.get("size")
    if (
        not download_url.startswith("https://")
        or not html_url.startswith("https://")
        or not isinstance(size, int)
        or size <= 0
    ):
        raise UpdateError("error.updateInvalidResponse", "invalid release asset")
    sha256 = _asset_digest(setup) or _checksum_from_asset(checksum, filename)
    if not sha256:
        raise UpdateError("error.updateMissingChecksum")
    return ReleaseInfo(
        version=version,
        parsed_version=parsed,
        notes=str(release.get("body") or "").strip(),
        published_at=str(release.get("published_at") or ""),
        html_url=html_url,
        download_url=download_url,
        checksum_url=checksum_url,
        size=size,
        sha256=sha256,
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(DOWNLOAD_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def verify_download(path: Path, release: ReleaseInfo) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == release.size
        and file_sha256(path) == release.sha256
    )


def _discard_partial(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Could not remove updater partial file %s", path, exc_info=True)


def download_release(
    release: ReleaseInfo,
    cancel: Event,
    progress: Callable[[int, int], None] | None = None,
    directory: Path = UPDATES_DIR,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / release.filename
    partial = target.with_suffix(target.suffix + ".part")
    if verify_download(target, release):
        if progress:
            progress(release.size, release.size)
        return target
    if target.exists():
        target.unlink()
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > release.size:
        _discard_partial(partial)
        offset = 0
    elif offset == release.size:
        if file_sha256(partial) == release.sha256:
            partial.replace(target)
            if progress:
                progress(release.size, release.size)
            return target
        _discard_partial(partial)
        offset = 0
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        free = release.size
    if free < release.size - offset:
        _discard_partial(partial)
        raise UpdateError("error.updateNoSpace")

    try:
        request = _request(release.download_url, range_start=offset)
        with _open(request, timeout=60.0) as response:
            final_url = str(getattr(response, "geturl", lambda: release.download_url)())
            if not final_url.startswith("https://"):
                raise UpdateError("error.updateInsecureUrl", final_url)
            status = getattr(response, "status", response.getcode())
            append = offset > 0 and status == 206
            if not append:
                offset = 0
            downloaded = offset
            with partial.open("ab" if append else "wb") as handle:
                if progress:
                    progress(downloaded, release.size)
                while True:
                    if cancel.is_set():
                        raise DownloadCancelled()
                    try:
                        chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                    except (URLError, OSError) as exc:
                        raise DownloadInterrupted(str(exc)) from exc
                    if not chunk:
                        break
                    try:
                        handle.write(chunk)
                    except OSError as exc:
                        raise UpdateError("error.updateNoSpace", str(exc)) from exc
                    downloaded += len(chunk)
                    if downloaded > release.size:
                        raise UpdateError("error.updateSizeMismatch")
                    if progress:
                        progress(downloaded, release.size)
    except DownloadCancelled:
        _discard_partial(partial)
        raise
    except DownloadInterrupted:
        raise
    except UpdateError:
        _discard_partial(partial)
        raise
    except HTTPError as exc:
        key = "error.updateRateLimit" if exc.code in (403, 429) else "error.updateDownload"
        _discard_partial(partial)
        raise UpdateError(key, f"HTTP {exc.code}") from exc
    except (URLError, OSError) as exc:
        # Connection setup and filesystem failures are terminal and cleaned;
        # response-read interruptions are wrapped as DownloadInterrupted above.
        _discard_partial(partial)
        raise UpdateError("error.updateDownload", str(exc)) from exc

    if partial.stat().st_size != release.size:
        _discard_partial(partial)
        raise UpdateError("error.updateSizeMismatch")
    if file_sha256(partial) != release.sha256:
        _discard_partial(partial)
        raise UpdateError("error.updateChecksumMismatch")
    partial.replace(target)
    return target


def build_update_launcher(setup_path: Path, app_pid: int) -> list[str]:
    """Build the detached waiter that runs the update Setup.

    The running application cannot let Inno Setup replace its own
    ``MeThemRecorder.exe`` while the process is alive: Windows keeps an
    exclusive lock on the executable, so the previous ``Popen`` → immediate
    ``destroy`` race surfaced as ``DeleteFile failed; code 5`` (access
    denied) on the user's machine.

    To close that race deterministically we hand the Setup launch to a
    detached PowerShell waiter that does three things:

    1. waits for the current application PID to disappear (so the OS has
       released the lock on the .exe), bounded by ``LAUNCHER_WAIT_SECONDS``
       so a wedged process can never block the update forever;
    2. starts the verified Setup with the same silent in-app-update flags;
    3. relaunches the newly installed application once Setup exits, so the
       user is back in the app without having to find the shortcut.

    The command is returned as an argument vector suitable for
    ``subprocess.Popen(..., creationflags=DETACHED_PROCESS)`` and is only
    used on frozen Windows installs. ``app_pid`` is captured on the app
    side *before* shutdown begins, so the waiter observes the real process
    lifetime even though the launching thread exits immediately.
    """
    if not IS_FROZEN or os.name != "nt":
        raise UpdateError("error.updateUnsupported")
    if app_pid <= 0:
        raise ValueError(f"invalid app pid for update launcher: {app_pid}")

    # Single-quoted literals keep the paths verbatim for PowerShell. The
    # Setup arguments are fixed for every in-app update, so they are encoded
    # as one -ArgumentList token rather than threaded through env vars.
    setup_literal = str(setup_path).replace("'", "''")
    setup_args = "/SILENT /NORESTART /UPDATEFROMAPP=1"
    # Every waiter action lands in one log next to the Setup (Inno appends
    # its own /LOG+ trace to the same file), so a silent update failure is
    # diagnosable from disk instead of guesswork.
    log_path = setup_path.parent / "update-install.log"
    log_literal = str(log_path).replace("'", "''")
    script = (
        f"$log='{log_literal}';"
        f"Add-Content -LiteralPath $log -Value \"$(Get-Date -Format s) waiter:"
        f" waiting for pid {int(app_pid)}\";"
        # Wait for the running app to exit so the OS has released the lock on
        # the .exe. The Setup itself also force-closes any lingering
        # MeThemRecorder.exe in PrepareToInstall, so this wait is
        # belt-and-suspenders; either path frees the .exe lock.
        f"try{{Wait-Process -Id {int(app_pid)} -Timeout {LAUNCHER_WAIT_SECONDS}}}catch{{}};"
        # Only proceed while the Setup still exists on disk — the user may
        # have cleaned the updates directory while we were waiting. The Setup
        # [Run] section relaunches the new app under IsAppUpdate, so the waiter
        # must not start a second copy.
        f"if(Test-Path -LiteralPath '{setup_literal}'){{"
        "Add-Content -LiteralPath $log -Value \"$(Get-Date -Format s) waiter:"
        " starting setup\";"
        f"try{{Start-Process -FilePath '{setup_literal}' "
        f"-ArgumentList '{setup_args} /LOG+=\"{log_literal}\"' -Wait;"
        "Add-Content -LiteralPath $log -Value \"$(Get-Date -Format s) waiter:"
        " setup exited\"}"
        "catch{Add-Content -LiteralPath $log -Value (\"$(Get-Date -Format s)"
        " waiter: setup failed: \" + $_.Exception.Message)}"
        "}else{"
        "Add-Content -LiteralPath $log -Value \"$(Get-Date -Format s) waiter:"
        " setup missing\""
        "}"
    )
    return [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-Command",
        script,
    ]


def cleanup_old_downloads(
    current_version: str = APP_VERSION, directory: Path = UPDATES_DIR
) -> None:
    if not directory.is_dir():
        return
    current = parse_version(current_version)
    for path in directory.iterdir():
        match = _SETUP_RE.fullmatch(path.name)
        if not match or not path.is_file():
            continue
        try:
            parsed = parse_version(match.group("version"))
        except ValueError:
            continue
        if parsed <= current:
            try:
                path.unlink()
            except OSError:
                log.debug("Could not remove old updater file %s", path, exc_info=True)
