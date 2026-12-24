"""Opt-in Rust WASAPI recording; source audio is read from a recoverable disk spool."""
from __future__ import annotations

import json
import logging
import math
import os
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

from audio.capture import CaptureError, CapturedStream, SessionState
from audio.devices import DeviceInfo
from audio.spool import SPOOL_SAMPLE_RATE, SpoolChunks
from config import RECORDINGS_DIR, RESOURCE_DIR

log = logging.getLogger(__name__)
_MAX_RESPONSE_BYTES = 1_048_576


def runtime_executable() -> Path:
    override = os.environ.get("ME_THEM_AUDIO_RUNTIME", "").strip()
    candidates = [Path(override)] if override else [
        RESOURCE_DIR / "audio-runtime" / "MeThemAudio.exe",
        RESOURCE_DIR / "build" / "audio-runtime" / "release" / "MeThemAudio.exe",
        RESOURCE_DIR / "build" / "audio-runtime" / "debug" / "MeThemAudio.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise CaptureError("Rust audio runtime is missing; run tools/build_audio_runtime.ps1")


class AudioRuntimeClient:
    def __init__(self, spool_root: Path, *, executable: Path | None = None, synthetic: bool = False) -> None:
        command = [str(executable or runtime_executable()), "--spool-root", str(Path(spool_root).resolve())]
        if synthetic:
            command.append("--synthetic")
        self._lock = threading.Lock()
        self._next_id = 0
        self._responses: queue.Queue = queue.Queue(maxsize=16)
        self._closed = False
        try:
            self.process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise CaptureError(f"Rust audio worker could not start: {exc}") from exc
        threading.Thread(target=self._read_stdout, name="audio-runtime-stdout", daemon=True).start()
        threading.Thread(target=self._read_stderr, name="audio-runtime-stderr", daemon=True).start()
        try:
            hello = self.request("hello")
            if hello.get("protocol_version") != 1 or hello.get("sample_rate") != SPOOL_SAMPLE_RATE:
                raise CaptureError("Rust audio protocol mismatch")
        except Exception:
            self.close(force=True)
            raise

    def _read_stdout(self) -> None:
        try:
            while line := self.process.stdout.readline(_MAX_RESPONSE_BYTES + 1):
                if len(line) > _MAX_RESPONSE_BYTES:
                    raise ValueError("audio worker response exceeds the size limit")
                value = json.loads(line)
                self._responses.put_nowait(value)
        except (OSError, ValueError, queue.Full):
            log.warning("Invalid audio worker response", exc_info=True)
        finally:
            try:
                self._responses.put_nowait(None)
            except queue.Full:
                pass

    def _read_stderr(self) -> None:
        try:
            while line := self.process.stderr.readline(4096):
                log.info("audio runtime: %s", line.decode("utf-8", errors="replace").rstrip())
        except (OSError, ValueError):
            pass

    def request(self, method: str, params: dict | None = None, *, timeout: float = 10.0) -> dict:
        with self._lock:
            if self._closed or self.process.poll() is not None:
                raise CaptureError("Rust audio worker stopped; its spool remains recoverable")
            self._next_id += 1
            request_id = self._next_id
            data = (json.dumps({"id": request_id, "method": method, "params": params or {}},
                               ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            if len(data) > _MAX_RESPONSE_BYTES:
                raise CaptureError("audio worker request exceeds the size limit")
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
                response = self._responses.get(timeout=timeout)
            except (OSError, ValueError, queue.Empty) as exc:
                self.close(force=True)
                raise CaptureError("Rust audio control failed; its spool remains recoverable") from exc
            if not isinstance(response, dict) or response.get("id") != request_id:
                self.close(force=True)
                raise CaptureError("Rust audio response mismatch; its spool remains recoverable")
            if not response.get("ok"):
                raise CaptureError(str(response.get("error") or "Rust audio operation failed"))
            result = response.get("result")
            if not isinstance(result, dict):
                raise CaptureError("invalid Rust audio result")
            return result

    def close(self, *, force: bool = False) -> None:
        if self._closed:
            return
        self._closed = True
        if force:
            self.process.kill()
        else:
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass
        try:
            self.process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=2.0)
        for handle in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                handle.close()
            except (OSError, ValueError):
                pass


def resolve_endpoint(device: DeviceInfo, endpoints: list[dict], label: str) -> str:
    from audio.output_follow import endpoint_name

    name = endpoint_name(device.name) if label == "them" else device.name
    candidates = [endpoint for endpoint in endpoints if endpoint.get("stream") == label]
    matches = [endpoint for endpoint in candidates if endpoint.get("name") == name]
    # These selections explicitly mean the current Windows default input.
    if label == "me" and name in {"Microsoft Sound Mapper - Input", "Primary Sound Capture Driver"}:
        matches = [endpoint for endpoint in candidates if endpoint.get("default") is True]
    if len(matches) != 1 or not isinstance(matches[0].get("id"), str):
        raise CaptureError(f"Selected device does not resolve uniquely to WASAPI: {device.name}")
    return matches[0]["id"]


class RustRecordingSession:
    def __init__(self, mic_device: DeviceInfo, loopback_device: DeviceInfo | None, *,
                 spool_root: Path | None = None, client_factory=AudioRuntimeClient) -> None:
        self.state = SessionState.IDLE
        self._lock = threading.RLock()
        self._device_lock = threading.Lock()
        self._client = None
        self._client_factory = client_factory
        self._spool_root = Path(spool_root or RECORDINGS_DIR / ".capture")
        self._spool_id = uuid.uuid4().hex
        self.spool_directory = self._spool_root / self._spool_id
        self.follow_output = False
        self._follower = None
        self._duration = 0.0
        self._last_refresh = float("-inf")
        self.capture_error = ""
        # Streams whose device failed while the recording went on with the
        # others (label -> technical reason). Only a failure of every stream
        # becomes ``capture_error`` and stops the recording.
        self.stream_errors: dict[str, str] = {}
        self._save_error = ""
        self._stopped_cleanly = False
        self.mic = self._stream(mic_device, "me")
        self.loopback = self._stream(loopback_device, "them") if loopback_device is not None else None

    @staticmethod
    def _stream(device: DeviceInfo, label: str):
        captured = CapturedStream(label, device, sample_rate=SPOOL_SAMPLE_RATE, channels=1)
        return SimpleNamespace(device=device, sample_rate=SPOOL_SAMPLE_RATE, stream=captured)

    def start(self) -> None:
        with self._lock:
            if self.state == SessionState.RECORDING:
                return
            if self.state != SessionState.IDLE:
                raise CaptureError("a stopped Rust recording cannot restart")
            client = self._client_factory(self._spool_root)
            self._client = client
            try:
                endpoints = client.request("devices").get("devices", [])
                params = {"session": self.spool_directory.name,
                          "me": resolve_endpoint(self.mic.device, endpoints, "me")}
                if self.loopback is not None:
                    params["them"] = resolve_endpoint(self.loopback.device, endpoints, "them")
                if raw_microphone_requested():
                    params["raw"] = ["me"]
                    log.info("Rust capture: requesting a raw microphone stream, without its optional effects")
                snapshot = client.request("start", params)
                for stream in self.streams():
                    stream.chunks = SpoolChunks(self.spool_directory, stream.label)
                self.state = SessionState.RECORDING
                self._update(snapshot)
            except Exception:
                client.close()
                for stream in self.streams():
                    if isinstance(stream.chunks, SpoolChunks):
                        stream.chunks.close()
                raise
        if self.follow_output and self.loopback is not None:
            from audio.output_follow import OutputFollower, endpoint_name

            self._follower = OutputFollower(endpoint_name(self.loopback.device.name), self.switch_loopback_endpoint)
            self._follower.start()
        log.info("capture: Rust WASAPI session started; spool=%s", self.spool_directory)

    def _update(self, snapshot: dict) -> None:
        duration = snapshot.get("duration")
        health_by_label = snapshot.get("streams")
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0 or not isinstance(health_by_label, dict):
            raise CaptureError("invalid Rust audio status snapshot")
        self._duration = max(self._duration, float(duration))
        self.capture_error = str(snapshot.get("capture_error") or "")
        stream_errors = snapshot.get("stream_errors") or {}
        if not isinstance(stream_errors, dict):
            raise CaptureError("invalid Rust audio status snapshot")
        self.stream_errors = {str(label): str(error) for label, error in stream_errors.items()}
        self._save_error = str(snapshot.get("save_error") or "")
        for stream in self.streams():
            health = health_by_label.get(stream.label, {})
            if not isinstance(health, dict) or not isinstance(health.get("chunks"), int) or health["chunks"] < 0:
                raise CaptureError("invalid Rust audio stream snapshot")
            with stream.lock:
                if isinstance(stream.chunks, SpoolChunks):
                    # Admit index entries only after the writer acknowledged
                    # them; a reader never observes a partially written tail.
                    stream.chunks.published_count = health["chunks"]
                stream.duration = self._duration
                for key in ("peak_rms", "gap_seconds", "gaps", "overflows", "max_callback_interval"):
                    if key in health:
                        setattr(stream, key, health[key])
        self._last_refresh = time.monotonic()

    def elapsed(self) -> float:
        with self._lock:
            if self.state == SessionState.IDLE:
                return 0.0
            if self._client is not None and not self._stopped_cleanly and time.monotonic() - self._last_refresh >= 0.1:
                try:
                    self._update(self._client.request("stats", timeout=2.0))
                except CaptureError as exc:
                    self.capture_error = str(exc)
                    self._last_refresh = time.monotonic()
            return self._duration

    def pause(self) -> None:
        with self._lock:
            if self.state == SessionState.RECORDING:
                self._update(self._client.request("pause"))
                self.state = SessionState.PAUSED

    def resume(self) -> None:
        with self._lock:
            if self.state == SessionState.PAUSED:
                self._update(self._client.request("resume"))
                self.state = SessionState.RECORDING

    def stop(self) -> None:
        with self._lock:
            if self.state == SessionState.IDLE or self._stopped_cleanly:
                return
            self.state = SessionState.STOPPED
            follower, self._follower = self._follower, None
        if follower is not None:
            follower.stop()
        with self._device_lock, self._lock:
            try:
                self._update(self._client.request("stop"))
            except CaptureError:
                # Disk errors retain both the worker's bounded pending queue and
                # the disk prefix. A repeated Stop performs its explicit retry.
                if self._client.process.poll() is None:
                    raise
                # Preserve a crashed worker's verified prefix and explicitly
                # warn that this capture is incomplete. Never pad corrupt bytes.
                self.capture_error = f"Audio worker exited; recovered its verified disk prefix: {self.spool_directory}"
                for stream in self.streams():
                    stream.chunks.published_count = None
                    recovered = stream.chunks.verified_prefix()
                    stream.duration = max(self._duration, recovered["duration"])
                    stream.peak_rms = recovered["peak_rms"]
                    stream.gaps = recovered["gaps"]
                    stream.gap_seconds = recovered["gap_seconds"]
                    self._duration = max(self._duration, recovered["duration"])
                for stream in self.streams():
                    stream.duration = self._duration
            self._stopped_cleanly = True
            self._client.close()

    def switch_loopback_endpoint(self, endpoint: str) -> bool:
        with self._device_lock, self._lock:
            if self.loopback is None or self.state not in (SessionState.RECORDING, SessionState.PAUSED):
                return False
            try:
                endpoints = self._client.request("devices").get("devices", [])
                selected = DeviceInfo(-1, endpoint, "Rust/WASAPI", 1, 0, float(SPOOL_SAMPLE_RATE), True)
                identifier = resolve_endpoint(selected, endpoints, "them")
                self._update(self._client.request("switch", {"device": identifier}))
                self.loopback.device = selected
                self.loopback.stream.device = selected
                return True
            except CaptureError:
                log.warning("Rust loopback could not follow the playing output", exc_info=True)
                return False

    def stop_for_discard(self) -> None:
        """Explicit user discard abandons pending audio, even when disk writes fail."""
        with self._lock:
            self.state = SessionState.STOPPED
            follower, self._follower = self._follower, None
        if follower is not None:
            follower.stop()
        with self._device_lock, self._lock:
            if self._client is not None:
                self._client.close(force=True)
            self._stopped_cleanly = True

    def discard_spool(self) -> None:
        """Remove only this stopped recording's spool after explicit user discard."""
        import shutil

        with self._lock:
            if self.state != SessionState.STOPPED or not self._stopped_cleanly:
                raise CaptureError("cannot discard a live audio spool")
            if self._client is not None and self._client.process.poll() is None:
                raise CaptureError("cannot discard an owned audio worker's spool")
            root = self._spool_root.resolve()
            target = self.spool_directory.resolve()
            # Verify the resolved absolute deletion target before any recursive
            # removal. A replacement path/junction can never select another session.
            if (target.parent != root or target.name != self._spool_id
                    or self.spool_directory.is_symlink() or self.spool_directory.is_junction()):
                raise CaptureError("audio discard target is outside this session's owned spool")
            for stream in self.streams():
                if isinstance(stream.chunks, SpoolChunks):
                    stream.chunks.close()
            if target.exists():
                shutil.rmtree(target)

    def streams(self) -> list[CapturedStream]:
        return [self.mic.stream] + ([] if self.loopback is None else [self.loopback.stream])


def raw_microphone_requested() -> bool:
    """BUG-102 experiment, off by default: ``ME_THEM_AUDIO_MIC_RAW=1`` opens the
    Rust backend's microphone as a raw stream. That skips the endpoint's optional
    effects (on the built-in Intel array: echo cancellation and noise
    suppression), so laptop speakers may leak into the microphone track."""
    return os.environ.get("ME_THEM_AUDIO_MIC_RAW", "").strip().lower() in {"1", "true", "yes", "on"}


def selected_session_class(*, save_materials: bool = True):
    from audio.capture import RecordingSession

    backend = os.environ.get("ME_THEM_AUDIO_BACKEND", "python").strip().lower()
    if backend not in {"python", "rust"}:
        raise CaptureError(f"Unknown audio backend: {backend}")
    return RustRecordingSession if backend == "rust" and save_materials else RecordingSession
