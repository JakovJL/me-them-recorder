"""JSON-lines client for the optional local inference worker."""
from __future__ import annotations

import json
import logging
import queue
import subprocess
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from config import DEFAULT_COMPUTE_TYPE, DEFAULT_WHISPER_MODEL, MODELS_CACHE, RUNTIME_DIR
from diarize.merge import SpeakerTurn
from runtime_manager import (
    SUPPORTED_RUNTIME_PROTOCOL_VERSIONS,
    active_runtime_path,
    protocol_capabilities,
    runtime_capabilities,
)
from transcribe.params import TranscribeParams
from transcribe.types import Segment


RUNTIME_WORKER_RESPONSE_TIMEOUT_SECONDS = 300.0
log = logging.getLogger(__name__)


class LocalRuntimeWorkerError(RuntimeError):
    """The external inference worker is absent, incompatible, or failed."""


def _params_payload(
    params: TranscribeParams, capabilities: frozenset[str] = frozenset()
) -> dict:
    value = asdict(params)
    value["temperatures"] = list(params.temperatures)
    # ``initial_prompt`` was added after the immutable cu121-v1 runtime was
    # published. Older workers reject unknown dataclass fields, so only send
    # the optional field when the installed runtime explicitly advertises it.
    if "initial_prompt" not in capabilities:
        value.pop("initial_prompt", None)
    return value


def _segments(value: object) -> list[Segment]:
    if not isinstance(value, list):
        raise LocalRuntimeWorkerError("invalid segment response")
    result: list[Segment] = []
    for item in value:
        if not isinstance(item, dict):
            raise LocalRuntimeWorkerError("invalid segment item")
        result.append(Segment(**item))
    return result


class RuntimeWorkerClient:
    """One persistent worker process shared by local engines and diarization."""

    def __init__(self, runtime_dir: Path = RUNTIME_DIR) -> None:
        self.runtime_dir = runtime_dir
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.RLock()
        self._next_id = 0
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._stdout_reader: threading.Thread | None = None
        self._stderr_reader: threading.Thread | None = None
        self._runtime_root: Path | None = None
        self._capabilities: frozenset[str] = frozenset()

    @staticmethod
    def _read_stdout(
        process: subprocess.Popen[str], output: queue.Queue[str | None]
    ) -> None:
        try:
            assert process.stdout is not None
            for line in process.stdout:
                output.put(line)
        finally:
            output.put(None)

    def _abort_process(self, process: subprocess.Popen[str]) -> None:
        if self._process is process:
            self._process = None
            self._runtime_root = None
            self._capabilities = frozenset()
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    @staticmethod
    def _read_stderr(process: subprocess.Popen[str]) -> None:
        assert process.stderr is not None
        for line in process.stderr:
            message = line.rstrip()
            if message:
                log.warning("local runtime worker: %s", message)

    def _start(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process
        runtime_root = active_runtime_path(self.runtime_dir)
        if runtime_root is None:
            raise LocalRuntimeWorkerError("local runtime is not installed")
        executable = runtime_root / "MeThemLocalRuntime.exe"
        startupinfo = None
        creationflags = 0
        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._process = subprocess.Popen(
            [str(executable)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            startupinfo=startupinfo,
            creationflags=creationflags,
        )
        self._stdout_queue = queue.Queue()
        self._stdout_reader = threading.Thread(
            target=self._read_stdout,
            args=(self._process, self._stdout_queue),
            name="local-runtime-output",
            daemon=True,
        )
        self._stdout_reader.start()
        self._stderr_reader = threading.Thread(
            target=self._read_stderr,
            args=(self._process,),
            name="local-runtime-errors",
            daemon=True,
        )
        self._stderr_reader.start()
        response = self._request("ping", {})
        if response.get("protocol_version") not in SUPPORTED_RUNTIME_PROTOCOL_VERSIONS:
            self.shutdown()
            raise LocalRuntimeWorkerError("local runtime protocol mismatch")
        advertised = response.get("capabilities", [])
        self._capabilities = frozenset(
            value for value in advertised if isinstance(value, str)
        ) if isinstance(advertised, list) else frozenset()
        # Compare only protocol features (e.g. initial_prompt). The manifest
        # additionally records the device variant (device:cuda/device:cpu),
        # which the worker intentionally does not advertise in its ping.
        if protocol_capabilities(self._capabilities) != protocol_capabilities(
            runtime_capabilities(self.runtime_dir)
        ):
            self.shutdown()
            raise LocalRuntimeWorkerError("local runtime capability mismatch")
        self._runtime_root = runtime_root
        return self._process

    def _request(
        self,
        method: str,
        params: dict,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> dict:
        with self._lock:
            process = self._process
            selected_root = active_runtime_path(self.runtime_dir)
            if (
                process is not None
                and process.poll() is None
                and selected_root is not None
                and self._runtime_root is not None
                and selected_root != self._runtime_root
            ):
                self._abort_process(process)
                process = None
            if process is None or process.poll() is not None:
                if method == "ping" and process is not None:
                    raise LocalRuntimeWorkerError("local runtime worker stopped")
                process = self._start()
            assert process.stdin is not None
            self._next_id += 1
            request_id = self._next_id
            try:
                process.stdin.write(json.dumps({
                    "id": request_id,
                    "method": method,
                    "params": params,
                }, ensure_ascii=False) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._process = None
                raise LocalRuntimeWorkerError("local runtime worker is unavailable") from exc
            while True:
                try:
                    line = self._stdout_queue.get(
                        timeout=RUNTIME_WORKER_RESPONSE_TIMEOUT_SECONDS
                    )
                except queue.Empty as exc:
                    self._abort_process(process)
                    raise LocalRuntimeWorkerError(
                        "local runtime worker response timed out"
                    ) from exc
                if line is None:
                    self._process = None
                    self._runtime_root = None
                    self._capabilities = frozenset()
                    raise LocalRuntimeWorkerError("local runtime worker exited")
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if message.get("id") != request_id:
                    self._abort_process(process)
                    raise LocalRuntimeWorkerError(
                        "local runtime worker returned an unexpected response"
                    )
                if message.get("event") == "progress":
                    if progress:
                        progress(int(message.get("done") or 0), int(message.get("total") or 0))
                    continue
                if not message.get("ok"):
                    raise LocalRuntimeWorkerError(str(message.get("error") or "local runtime failed"))
                result = message.get("result")
                return result if isinstance(result, dict) else {"value": result}

    def ensure_model(self, model_size: str, compute_type: str, params: TranscribeParams) -> None:
        capabilities = runtime_capabilities(self.runtime_dir)
        self._request("ensure_model", {
            "model_size": model_size,
            "compute_type": compute_type,
            "models_cache": str(MODELS_CACHE),
            "transcribe_params": _params_payload(params, capabilities),
        })

    def transcribe(
        self,
        audio_path: Path,
        model_size: str,
        compute_type: str,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> list[Segment]:
        capabilities = runtime_capabilities(self.runtime_dir)
        result = self._request("transcribe", {
            "audio_path": str(Path(audio_path).resolve()),
            "model_size": model_size,
            "compute_type": compute_type,
            "models_cache": str(MODELS_CACHE),
            "transcribe_params": _params_payload(params, capabilities),
        }, progress)
        return _segments(result.get("segments"))

    def transcribe_array(
        self,
        samples: np.ndarray,
        model_size: str,
        compute_type: str,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> list[Segment]:
        capabilities = runtime_capabilities(self.runtime_dir)
        temp_path = ""
        try:
            with tempfile.NamedTemporaryFile(
                prefix="me-them-live-", suffix=".npy", delete=False
            ) as handle:
                temp_path = handle.name
                np.save(handle, np.asarray(samples, dtype=np.float32), allow_pickle=False)
            result = self._request("transcribe_array", {
                "samples_path": temp_path,
                "model_size": model_size,
                "compute_type": compute_type,
                "models_cache": str(MODELS_CACHE),
                "transcribe_params": _params_payload(params, capabilities),
            }, progress)
            return _segments(result.get("segments"))
        finally:
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)

    def align_and_diarize(
        self,
        audio_path: Path,
        model_size: str,
        compute_type: str,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        max_speakers: int | None = None,
    ) -> list[Segment]:
        capabilities = runtime_capabilities(self.runtime_dir)
        result = self._request("align_and_diarize", {
            "audio_path": str(Path(audio_path).resolve()),
            "model_size": model_size,
            "compute_type": compute_type,
            "models_cache": str(MODELS_CACHE),
            "transcribe_params": _params_payload(params, capabilities),
            "max_speakers": max_speakers,
        }, progress)
        return _segments(result.get("segments"))

    def diarize(
        self,
        audio_path: Path,
        min_speakers: int | None = None,
        max_speakers: int | None = None,
    ) -> list[SpeakerTurn]:
        result = self._request("diarize", {
            "audio_path": str(Path(audio_path).resolve()),
            "models_cache": str(MODELS_CACHE),
            "min_speakers": min_speakers,
            "max_speakers": max_speakers,
        })
        turns = result.get("turns")
        if not isinstance(turns, list):
            raise LocalRuntimeWorkerError("invalid diarization response")
        return [SpeakerTurn(**turn) for turn in turns if isinstance(turn, dict)]

    def process_running(self) -> bool:
        """Whether a worker process exists, without taking the request lock.

        Callers deciding whether a release has anything to stop must not block
        behind an in-flight request, so this reads the process handle directly.
        Advisory by design: it may race a concurrent start or stop.
        """
        process = self._process
        return process is not None and process.poll() is None

    def shutdown(self) -> None:
        with self._lock:
            process, self._process = self._process, None
            self._runtime_root = None
            self._capabilities = frozenset()
            if process is None:
                return
            if process.poll() is None:
                try:
                    assert process.stdin is not None
                    self._next_id += 1
                    process.stdin.write(json.dumps({
                        "id": self._next_id, "method": "shutdown", "params": {}
                    }) + "\n")
                    process.stdin.flush()
                    process.wait(timeout=5)
                except Exception:
                    process.terminate()

    def shutdown_soon(self) -> None:
        """Stop the worker without waiting out an in-flight request.

        ``shutdown()`` serializes on the request lock, and a cold WhisperX load
        holds it for minutes; the bridge thread that switches engines cannot
        wait that long. When the lock is free the worker stops inline (the lock
        is reentrant, so the stop owns it end to end); otherwise a daemon thread
        stops the worker as soon as the current request finishes.
        """
        if self._lock.acquire(blocking=False):
            try:
                self.shutdown()
            finally:
                self._lock.release()
            return
        threading.Thread(
            target=self.shutdown, name="local-runtime-release", daemon=True
        ).start()


_CLIENT = RuntimeWorkerClient()


def get_runtime_client() -> RuntimeWorkerClient:
    return _CLIENT


def shutdown_runtime_client() -> None:
    _CLIENT.shutdown()


def shutdown_runtime_client_soon() -> None:
    _CLIENT.shutdown_soon()


class LocalRuntimeEngine:
    """WhisperXEngine-compatible proxy used by the frozen main app."""

    def __init__(
        self,
        model_size: str = DEFAULT_WHISPER_MODEL,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        models_cache: Path = MODELS_CACHE,
    ) -> None:
        self.model_size = model_size
        self.compute_type = compute_type
        self.models_cache = models_cache
        # Whether the worker has confirmed the model is in memory. Mirrors
        # WhisperXEngine's ``_model`` guard so the loading stage fires only
        # on the first cold call, not on every live chunk.
        self._model_loaded = False

    def runtime_released(self) -> None:
        """Mark the proxy cold after its persistent worker was terminated."""
        self._model_loaded = False

    def _ensure_model(
        self,
        params: TranscribeParams,
        stage: Optional[Callable[[str], None]] = None,
        phase: str = "transcribing",
    ) -> None:
        """Ask the worker to load the model, reporting the load phase.

        The Popen worker start and its in-process model load happen inside
        this request, so ``stage`` sees ``loading_model`` while the worker
        is cold and the caller's ``phase`` once it has confirmed the model
        is ready — mirroring WhisperXEngine so dev and frozen builds show
        the same honest phases.
        """
        if self._model_loaded:
            return
        if stage is not None:
            stage("loading_model")
        get_runtime_client().ensure_model(self.model_size, self.compute_type, params)
        self._model_loaded = True
        if stage is not None:
            stage(phase)

    def transcribe(
        self, audio_path: Path, params: TranscribeParams, progress=None,
        stage: Optional[Callable[[str], None]] = None,
    ):
        self._ensure_model(params, stage=stage, phase="transcribing")
        return get_runtime_client().transcribe(
            audio_path, self.model_size, self.compute_type, params, progress
        )

    def transcribe_array(
        self, samples, params: TranscribeParams, progress=None,
        stage: Optional[Callable[[str], None]] = None,
    ):
        self._ensure_model(params, stage=stage, phase="transcribing")
        return get_runtime_client().transcribe_array(
            samples, self.model_size, self.compute_type, params, progress
        )

    def align_and_diarize(
        self, audio_path: Path, params: TranscribeParams, progress=None,
        max_speakers: int | None = None,
        stage: Optional[Callable[[str], None]] = None,
    ):
        self._ensure_model(params, stage=stage, phase="diarizing")
        return get_runtime_client().align_and_diarize(
            audio_path,
            self.model_size,
            self.compute_type,
            params,
            progress,
            max_speakers,
        )


def runtime_diarize(
    audio_path: Path,
    min_speakers: int | None = None,
    max_speakers: int | None = None,
) -> list[SpeakerTurn]:
    return get_runtime_client().diarize(audio_path, min_speakers, max_speakers)
