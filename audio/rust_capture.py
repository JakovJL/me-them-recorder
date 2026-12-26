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

from audio import mic_mode
from audio.capture import CaptureError, CapturedStream, SessionState
from audio.device_kind import Used
from audio.devices import DeviceInfo
from audio.spool import SPOOL_SAMPLE_RATE, SpoolChunks
from config import RECORDINGS_DIR, RESOURCE_DIR

log = logging.getLogger(__name__)
_MAX_RESPONSE_BYTES = 1_048_576
# These selections mean "the current Windows default microphone", not a device.
_DEFAULT_INPUTS = {"Microsoft Sound Mapper - Input", "Primary Sound Capture Driver"}
# How often the Windows default microphone is looked up during a recording, the
# longest pause before a microphone that does not open is tried again, and how
# long a reopened one must work before the pauses start over.
MIC_FOLLOW_SECONDS = 0.5
MIC_RETRY_MAX_SECONDS = 30.0
MIC_PROVEN_SECONDS = 5.0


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
        self.switch_streams: list[str] = []
        self.follows_outputs = False
        try:
            hello = self.request("hello")
            if hello.get("protocol_version") != 1 or hello.get("sample_rate") != SPOOL_SAMPLE_RATE:
                raise CaptureError("Rust audio protocol mismatch")
            # An older worker would take a microphone switch for a system-sound one.
            self.switch_streams = [str(label) for label in hello.get("switch_streams") or []]
            # An older worker records one output and needs an OutputFollower.
            self.follows_outputs = hello.get("follows_outputs") is True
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
    if label == "me" and name in _DEFAULT_INPUTS:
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
        # Outputs the worker records, by endpoint id; ``None`` when it does
        # not say (an older one records the chosen output).
        self._outputs: tuple[str, ...] | None = None
        self._save_error = ""
        self._stopped_cleanly = False
        # Processing mode of the microphone (BUG-110, ``audio.mic_mode``).
        self._mic_endpoint: dict = {}
        self._mic_mode: mic_mode.MicModeKeeper | None = None
        self._mic_moving = False
        # Wakes the thread that keeps the microphone (BUG-114).
        self._mic_wake = threading.Event()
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
                follow = self.follow_output and self.loopback is not None
                if self.loopback is not None:
                    params["them"] = resolve_endpoint(self.loopback.device, endpoints, "them")
                    if follow and getattr(client, "follows_outputs", False):
                        # The worker records every output that plays by itself.
                        params["follow_outputs"] = True
                        follow = False
                if self._choose_mic_mode(params["me"], endpoints):
                    params["raw"] = ["me"]
                    log.info("Rust capture: requesting a raw microphone stream, without its optional effects")
                if "me" in getattr(client, "switch_streams", []):
                    # A lost microphone is opened again and must not end the recording.
                    params["reopen"] = ["me"]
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
        if follow:
            from audio.output_follow import OutputFollower, endpoint_name

            self._follower = OutputFollower(endpoint_name(self.loopback.device.name), self.switch_loopback_endpoint)
            self._follower.start()
        if "reopen" in params:
            threading.Thread(target=self._keep_microphone, name="capture-mic-follow", daemon=True).start()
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
        if "me" in self.stream_errors:
            self._mic_wake.set()
        outputs = snapshot.get("outputs")
        self._outputs = tuple(map(str, outputs)) if isinstance(outputs, list) else None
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

    # -- which microphone (BUG-114) -------------------------------------------
    def _keep_microphone(self) -> None:
        """Thread: follow the Windows default microphone and reopen a lost one.

        A microphone chosen by name is never replaced by another one; it is
        only opened again once it is back.
        """
        from audio.output_meters import OutputMeters

        meters = None
        if self.mic.device.name in _DEFAULT_INPUTS:
            try:
                meters = OutputMeters()  # COM is per thread
            except OSError:
                log.warning("capture: the default microphone is not followed", exc_info=True)
        tried, pause, retry_at, proven_at = None, MIC_FOLLOW_SECONDS, float("-inf"), float("-inf")
        try:
            while True:
                self._mic_wake.wait(MIC_FOLLOW_SECONDS)
                self._mic_wake.clear()
                if self.state not in (SessionState.RECORDING, SessionState.PAUSED):
                    return
                now = time.monotonic()
                default = meters.default_input_id() if meters is not None else None
                if "me" not in self.stream_errors and default in (None, self._mic_endpoint.get("id")):
                    if now >= proven_at:
                        tried, pause, retry_at = None, MIC_FOLLOW_SECONDS, float("-inf")
                    continue
                if default != tried:
                    pause = MIC_FOLLOW_SECONDS  # something was plugged in: no reason to wait
                elif now < retry_at:
                    continue
                tried = default
                self._reopen_microphone()
                # Also after a success: some devices open and fail at once.
                proven_at = now + MIC_PROVEN_SECONDS
                retry_at = now + pause
                pause = min(pause * 2, MIC_RETRY_MAX_SECONDS)
        except Exception:  # noqa: BLE001 - the running stream goes on
            log.exception("capture: the microphone is no longer followed")
        finally:
            if meters is not None:
                meters.close()

    def _reopen_microphone(self) -> None:
        """Open what the selection means now; the worker keeps the old stream until then."""
        with self._device_lock, self._lock:
            if self.state not in (SessionState.RECORDING, SessionState.PAUSED) or self._stopped_cleanly:
                return
            lost = self.stream_errors.get("me")
            kept = self._mic_endpoint, self._mic_mode
            try:
                endpoints = self._client.request("devices").get("devices", [])
                identifier = resolve_endpoint(self.mic.device, endpoints, "me")
                if lost is None and identifier == self._mic_endpoint.get("id"):
                    return
                raw = self._choose_mic_mode(identifier, endpoints)
                self._update(self._client.request(
                    "switch", {"stream": "me", "device": identifier, "raw": raw},
                ))
            except CaptureError as exc:
                self._mic_endpoint, self._mic_mode = kept
                log.info("capture: the microphone did not move: %s", exc)
                return
            log.info("capture: microphone is now %r (%s)", self._mic_name(),
                     f"the previous one stopped: {lost}" if lost else "the Windows default changed")

    # -- microphone mode -----------------------------------------------------
    def _choose_mic_mode(self, identifier: str, endpoints: list[dict]) -> bool:
        """Whether the microphone starts raw; prepares the loss watch."""
        self._mic_endpoint = next((dict(item) for item in endpoints if item.get("id") == identifier), {})
        configured = mic_mode.configured_mode()
        raw = mic_mode.recall_raw(self._mic_name()) if configured is None else configured
        self._mic_mode = mic_mode.MicModeKeeper(
            SPOOL_SAMPLE_RATE, raw=raw,
            fixed=configured is not None or "me" not in getattr(self._client, "switch_streams", []),
        )
        return raw

    def _mic_name(self) -> str:
        return str(self._mic_endpoint.get("name") or "")

    def _watch_mic_mode(self, snapshot: dict) -> None:
        """Judge the exact frame counters of a fresh ``stats`` snapshot."""
        keeper = self._mic_mode
        counters = (snapshot.get("device_diagnostics") or {}).get("me")
        if keeper is None or self._mic_moving or not isinstance(counters, dict):
            return
        proved = keeper.proved
        try:
            target = keeper.counted(
                time.monotonic(), int(counters.get("source_frames") or 0),
                int(counters.get("position_gap_frames") or 0),
            )
        except Exception:  # noqa: BLE001 - choosing a mode must never stop the clock
            self._mic_mode = None
            log.exception("capture: microphone mode is no longer watched")
            return
        if target is not None:
            self._mic_moving = True
            threading.Thread(
                target=self._move_microphone, args=(target, keeper), name="capture-mic-mode", daemon=True,
            ).start()
        elif keeper.proved and not proved:
            mic_mode.remember(self._mic_name(), keeper.raw)

    def _move_microphone(self, raw: bool, keeper: mic_mode.MicModeKeeper) -> None:
        """Reopen the microphone in the other mode; the worker swaps without a pause.

        ``keeper`` decided for the microphone it measured, which may have been
        replaced by another one since.
        """
        name = "raw" if raw else "default"
        try:
            with self._device_lock, self._lock:
                if self.state not in (SessionState.RECORDING, SessionState.PAUSED) or self._stopped_cleanly:
                    return
                if self._mic_mode is not keeper or not keeper.may_move(
                    time.monotonic(),
                    mic_mode.other_readers(self._mic_name(), (self._client.process.pid,)),
                ):
                    return
                loss = 100 * (self._mic_mode.last_loss or 0.0)
                try:
                    snapshot = self._client.request(
                        "switch", {"stream": "me", "device": self._mic_endpoint.get("id"), "raw": raw},
                    )
                except CaptureError:
                    self._mic_mode.failed(time.monotonic())
                    log.info("capture: microphone did not move to the %s mode (%.1f %% lost)",
                             name, loss, exc_info=True)
                    return
                self._mic_mode.moved(raw)
                self._update(snapshot)
                if not raw:
                    mic_mode.remember(self._mic_name(), False)
            log.info("capture: microphone moved to the %s mode (lost audio, %.1f %%)", name, loss)
        except Exception:  # noqa: BLE001 - the running stream goes on
            log.exception("capture: microphone mode change failed")
        finally:
            self._mic_moving = False

    def elapsed(self) -> float:
        with self._lock:
            if self.state == SessionState.IDLE:
                return 0.0
            if self._client is not None and not self._stopped_cleanly and time.monotonic() - self._last_refresh >= 0.1:
                try:
                    snapshot = self._client.request("stats", timeout=2.0)
                    self._update(snapshot)
                    self._watch_mic_mode(snapshot)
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
        self._mic_wake.set()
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
            if self._mic_mode is not None and self._mic_mode.proved:
                mic_mode.remember(self._mic_name(), self._mic_mode.raw)
            self._client.close()

    def switch_loopback_endpoint(self, endpoint: str) -> bool:
        """Follow the playing output for a worker that cannot do it itself."""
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
        self._mic_wake.set()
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

    def devices_in_use(self) -> Used:
        """Which endpoints are recorded right now, by id."""
        from audio.output_follow import endpoint_name

        them = None
        if self.loopback is not None:
            them = ((endpoint_name(self.loopback.device.name),) if self._outputs is None
                    else self._outputs)
        return Used(
            me="" if "me" in self.stream_errors else str(self._mic_endpoint.get("id") or ""),
            them=them, auto_me=self.mic.device.name in _DEFAULT_INPUTS, auto_them=self.follow_output,
        )

    def streams(self) -> list[CapturedStream]:
        return [self.mic.stream] + ([] if self.loopback is None else [self.loopback.stream])


def selected_session_class(*, save_materials: bool = True):
    from audio.capture import RecordingSession

    backend = os.environ.get("ME_THEM_AUDIO_BACKEND", "python").strip().lower()
    if backend not in {"python", "rust"}:
        raise CaptureError(f"Unknown audio backend: {backend}")
    return RustRecordingSession if backend == "rust" and save_materials else RecordingSession
