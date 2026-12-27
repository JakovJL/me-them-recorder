"""Thread-safe JSON-lines client for the native streaming sidecar."""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Callable

import numpy as np

from config import LIVE_MODELS_DIR, LIVE_RUNTIME_DIR
from live_runtime_manager import executable_path
from transcribe.runtime_cpu import (
    AffinityChoice,
    apply_process_affinity,
    choose_affinity,
    cpu_model_name,
    cpu_sets,
    current_affinity,
    describe_affinity,
    windows_build,
)

log = logging.getLogger(__name__)
RESPONSE_TIMEOUT_SECONDS = 30.0
# transcribe.cpp runs min(8, allowed logical CPUs) lockstep ggml threads. On a
# hyper-threaded laptop that puts two threads on every core, and under normal
# background load one descheduled thread stalls the whole encoder/decoder step:
# a real Call replay on RTX/Vulkan ran at RTF 0.39-0.73 unrestricted versus
# 0.15-0.23 on one logical CPU per core, strict CPU 1.18 versus 0.385, with
# byte-identical text (BUG-047). The native count follows the child's affinity
# mask on every step, so restricting the mask restricts the threads.
DEFAULT_CPU_POLICY = "performance"
# A hybrid CPU with fewer physical performance cores than this keeps every
# physical core instead: a 2P+8E laptop would otherwise run a two-thread pool.
# On the CPU backend two CPUs cost 1.4x, measured both on a 4-core laptop and
# on a 2P+8E i5-1335U. Between three and four P cores the floor is an estimate.
MIN_PERFORMANCE_CORES = 4
# With the model on the GPU only the small RNN-T predictor/joint steps stay on
# the CPU, and every step waits for its slowest thread. A CPU with few
# performance cores (2P+8E i5-1335U, Iris Xe, on battery) gives them ONE:
# the Windows audio engine needs the others for the microphone. On two cores
# recognition alone cost the microphone 0.5-2 % of its audio, on one 0-0.2 %,
# for RTF 0.56 instead of 0.51 (two channels), less CPU time and identical
# text. All ten cores were slower under load (RTF 0.65 against 0.39 on two)
# and lost audio too. The CPU backend needs them all, so the mask follows the
# backend the model landed on.
GPU_MIN_PERFORMANCE_CORES = 2
# Cap of transcribe.cpp's default_n_threads() in the pinned runtime (63a44d9).
NATIVE_THREAD_CAP = 8


def default_cpu_affinity() -> int | None:
    """One logical CPU per highest-performance allowed physical core.

    Best effort: a topology the helpers cannot express (non-Windows, more than
    64 CPUs, API failure) or a selection equal to the allowed mask keeps the
    inherited launch mask. If Windows reports only one efficiency class this
    uses one logical CPU per physical core, as before; a hybrid CPU with fewer
    than ``MIN_PERFORMANCE_CORES`` performance cores does the same.
    """
    try:
        allowed = current_affinity()
        choice = choose_affinity(
            cpu_sets(), allowed, DEFAULT_CPU_POLICY,
            min_performance_cores=MIN_PERFORMANCE_CORES,
        )
    except Exception as exc:  # noqa: BLE001 - an optimization never blocks the runtime
        log.info("live runtime: preferred-core affinity unavailable: %s", exc)
        return None
    _log_cpu_topology(choice, allowed)
    return None if choice.mask == allowed else choice.mask


def default_gpu_affinity() -> int | None:
    """The cores for a model that runs on the GPU.

    All performance cores when there are ``MIN_PERFORMANCE_CORES`` of them, one
    when there are fewer. None keeps the launch mask: the CPU has one
    efficiency class, fewer than ``GPU_MIN_PERFORMANCE_CORES`` performance
    cores, or no readable topology (``default_cpu_affinity`` already logged
    that).
    """
    try:
        choice = choose_affinity(
            cpu_sets(), current_affinity(), DEFAULT_CPU_POLICY,
            min_performance_cores=GPU_MIN_PERFORMANCE_CORES,
        )
    except Exception:  # noqa: BLE001 - an optimization never blocks the runtime
        return None
    if len(choice.classes) < 2 or choice.policy != DEFAULT_CPU_POLICY:
        return None
    if choice.classes[0][1] >= MIN_PERFORMANCE_CORES:
        return choice.mask
    # The last one: the first core also serves most interrupts.
    return 1 << (choice.mask.bit_length() - 1)


def _log_cpu_topology(choice: AffinityChoice, allowed: int) -> None:
    """One line per client: what Windows reported and what was derived from it.

    A log from another PC then shows whether the policy had anything to act on
    (the efficiency classes), why the mask is what it is, and how many native
    threads that mask implies. ``expected_threads`` is derived from the mask
    (the sidecar protocol has no thread-count field), not measured.
    """
    try:
        log.info(
            "live runtime: cpu topology: cpu=%r windows_build=%s %s expected_threads=%d",
            cpu_model_name() or "unknown",
            windows_build() or "unknown",
            describe_affinity(choice, allowed),
            min(NATIVE_THREAD_CAP, choice.selected_cpus),
        )
    except Exception:  # noqa: BLE001 - a diagnostic never changes the launch
        log.debug("live runtime: cpu topology log failed", exc_info=True)


class LiveRuntimeWorkerError(RuntimeError):
    pass


class LiveRuntimeClient:
    def __init__(
        self,
        *,
        runtime_dir: Path = LIVE_RUNTIME_DIR,
        model_root: Path = LIVE_MODELS_DIR,
        executable: Path | None = None,
        event_handler: Callable[[dict], None] | None = None,
        cpu_affinity: int | None = None,
        gpu_affinity: int | None = None,
        strict_cpu_affinity: bool = True,
        vulkan_devices: tuple[int, ...] | None = None,
    ) -> None:
        for name, mask in (("cpu_affinity", cpu_affinity), ("gpu_affinity", gpu_affinity)):
            if mask is not None and (
                isinstance(mask, bool) or not isinstance(mask, int) or mask <= 0
            ):
                raise ValueError(f"{name} must be a positive integer bitmask")
        if vulkan_devices is not None:
            devices = tuple(vulkan_devices)
            if not devices or any(
                isinstance(index, bool) or not isinstance(index, int) or index < 0
                for index in devices
            ):
                raise ValueError(
                    "vulkan_devices must be a non-empty tuple of non-negative indexes"
                )
            vulkan_devices = devices
        self.runtime_dir = runtime_dir
        self.model_root = model_root
        self.executable = executable
        self.event_handler = event_handler
        self.cpu_affinity = cpu_affinity
        # Replaces ``cpu_affinity`` while the loaded model runs on a GPU.
        self.gpu_affinity = gpu_affinity
        # Diagnostics demand their exact mask; the product default is only an
        # optimization and falls back to the inherited process mask.
        self.strict_cpu_affinity = bool(strict_cpu_affinity)
        # Verified app-applied mask (None: inherited or not verified).
        self.applied_cpu_affinity: int | None = None
        self._affinity_failed = False
        self.vulkan_devices = vulkan_devices
        self._process: subprocess.Popen[str] | None = None
        self._retired = False
        self._hello_result: dict | None = None
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, tuple[threading.Event, dict]] = {}
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None

    def _fail_pending(self, message: str) -> None:
        with self._state_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for event, slot in pending:
            slot["error"] = message
            event.set()

    def _read_stdout(self, process: subprocess.Popen[str]) -> None:
        protocol_error: str | None = None
        try:
            assert process.stdout is not None
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("live runtime emitted invalid stdout: %r", line[:160])
                    protocol_error = "live runtime protocol error: invalid JSON"
                    break
                if not isinstance(message, dict):
                    log.warning("live runtime emitted a non-object response")
                    protocol_error = "live runtime protocol error: object required"
                    break
                request_id = message.get("id")
                if type(request_id) is int:
                    with self._state_lock:
                        pending = self._pending.pop(request_id, None)
                    if pending is not None:
                        event, slot = pending
                        slot["message"] = message
                        event.set()
                        continue
                    log.warning("live runtime emitted unknown response id: %s", request_id)
                    protocol_error = (
                        f"live runtime protocol error: unknown response id {request_id}"
                    )
                    break
                if self.event_handler is not None:
                    try:
                        self.event_handler(message)
                    except Exception:  # noqa: BLE001
                        log.exception("live runtime event handler failed")
        finally:
            if protocol_error is not None and process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
            if self._process is process:
                self._process = None
                self._hello_result = None
            self._fail_pending(protocol_error or "live runtime worker exited")

    @staticmethod
    def _read_stderr(process: subprocess.Popen[str]) -> None:
        assert process.stderr is not None
        for line in process.stderr:
            message = line.rstrip()
            if message:
                log.warning("live runtime: %s", message)

    def _child_environment(self) -> dict[str, str] | None:
        """Build a copied child-only environment; never mutate os.environ."""
        if self.vulkan_devices is None:
            return None
        environment = os.environ.copy()
        environment["GGML_VK_VISIBLE_DEVICES"] = ",".join(
            str(index) for index in self.vulkan_devices
        )
        return environment

    @staticmethod
    def _abandon_process(process: subprocess.Popen[str]) -> None:
        """Kill and reap only a newly spawned child whose launch controls failed."""
        try:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5.0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def _start(self) -> subprocess.Popen[str]:
        if self._retired:
            raise LiveRuntimeWorkerError("live runtime client is retired")
        process = self._process
        if process is not None and process.poll() is None:
            return process
        executable = self.executable or executable_path(self.runtime_dir)
        startupinfo = None
        creationflags = 0
        if hasattr(subprocess, "STARTUPINFO"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        options: dict = {}
        environment = self._child_environment()
        if environment is not None:
            options["env"] = environment

        def spawn() -> subprocess.Popen[str]:
            try:
                return subprocess.Popen(
                    [str(executable), "--model-root", str(self.model_root.resolve())],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                    startupinfo=startupinfo,
                    creationflags=creationflags,
                    **options,
                )
            except OSError as exc:
                raise LiveRuntimeWorkerError(str(exc)) from exc

        process = spawn()
        self.applied_cpu_affinity = None
        self._affinity_failed = False
        if self.cpu_affinity is not None:
            # Applied before any request, so the session initializes on the
            # requested CPUs; a strict failure must not leave an unconfigured
            # child.
            try:
                apply_process_affinity(process, self.cpu_affinity)
            except Exception as exc:  # noqa: BLE001
                # Readback may fail after the mask was already changed. A new
                # process is needed to recover its inherited affinity safely.
                self._abandon_process(process)
                if process.poll() is None:
                    # Keep the only handle to a child whose termination could
                    # not be confirmed, but never let it service requests.
                    self._process = process
                    self._retired = True
                    raise LiveRuntimeWorkerError(
                        "live runtime could not stop child after affinity failure"
                    ) from exc
                if self.strict_cpu_affinity:
                    raise LiveRuntimeWorkerError(
                        f"live runtime cpu affinity failed: {exc}"
                    ) from exc
                if self._retired:
                    raise LiveRuntimeWorkerError("live runtime client is retired") from exc
                process = spawn()
                self._affinity_failed = True
                log.warning(
                    "live runtime: cpu affinity %#x could not be verified; "
                    "restarted without app affinity (inherited mask): %s",
                    self.cpu_affinity, exc,
                )
            else:
                self.applied_cpu_affinity = self.cpu_affinity
                log.info("live runtime: cpu affinity %#x", self.cpu_affinity)
        self._process = process
        if self._retired:
            self.close(force=True)
            raise LiveRuntimeWorkerError("live runtime client is retired")
        self._stdout_thread = threading.Thread(
            target=self._read_stdout,
            args=(process,),
            name="live-runtime-output",
            daemon=True,
        )
        self._stderr_thread = threading.Thread(
            target=self._read_stderr,
            args=(process,),
            name="live-runtime-errors",
            daemon=True,
        )
        self._stdout_thread.start()
        self._stderr_thread.start()
        return process

    def _request(self, method: str, params: dict, timeout: float = RESPONSE_TIMEOUT_SECONDS) -> dict:
        process = self._start()
        with self._state_lock:
            self._next_id += 1
            request_id = self._next_id
            event = threading.Event()
            slot: dict = {}
            self._pending[request_id] = (event, slot)
        payload = json.dumps(
            {"id": request_id, "method": method, "params": params},
            ensure_ascii=False,
            separators=(",", ":"),
        ) + "\n"
        try:
            with self._write_lock:
                if self._retired or process.poll() is not None or process.stdin is None:
                    raise BrokenPipeError
                process.stdin.write(payload)
                process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            with self._state_lock:
                self._pending.pop(request_id, None)
            raise LiveRuntimeWorkerError("live runtime worker is unavailable") from exc
        if not event.wait(timeout):
            with self._state_lock:
                self._pending.pop(request_id, None)
            self.close(force=True)
            raise LiveRuntimeWorkerError("live runtime response timed out")
        if "error" in slot:
            raise LiveRuntimeWorkerError(str(slot["error"]))
        message = slot.get("message")
        if not isinstance(message, dict) or not message.get("ok"):
            error = message.get("error") if isinstance(message, dict) else None
            if isinstance(error, dict):
                error = error.get("message") or error.get("code")
            raise LiveRuntimeWorkerError(str(error or "live runtime request failed"))
        result = message.get("result")
        return result if isinstance(result, dict) else {"value": result}

    def hello(self) -> dict:
        if self._hello_result is None:
            result = self._request("hello", {})
            if result.get("protocol_version") != 1:
                self.close(force=True)
                raise LiveRuntimeWorkerError("live runtime protocol mismatch")
            self._hello_result = result
        return self._hello_result

    def load_model(self, path: Path, backend: str = "auto") -> dict:
        resolved = path.resolve()
        try:
            resolved.relative_to(self.model_root.resolve())
        except ValueError as exc:
            raise LiveRuntimeWorkerError("model path is outside live model root") from exc
        result = self._request(
            "load_model", {"path": str(resolved), "backend": backend}
        )
        self._follow_backend(str(result.get("backend") or ""))
        return result

    def _follow_backend(self, backend: str) -> None:
        """Pin the child to the cores that suit where the model landed.

        The runtime re-reads its mask on every step, so this changes the native
        thread count without a restart. Best effort: a failure keeps the model
        and leaves this child's mask alone from then on.
        """
        process = self._process
        if (
            self.gpu_affinity is None or process is None or not backend
            or self._affinity_failed
        ):
            return
        on_cpu = backend.lower().startswith("cpu")
        if on_cpu and self.applied_cpu_affinity == self.cpu_affinity:
            return
        try:
            allowed = current_affinity()
            mask = (self.cpu_affinity or allowed) if on_cpu else self.gpu_affinity
            if mask == self.applied_cpu_affinity:
                return
            apply_process_affinity(process, mask, allowed=allowed)
        except Exception as exc:  # noqa: BLE001
            # The readback may fail after the mask changed: it is now unknown.
            self._affinity_failed = True
            self.applied_cpu_affinity = None
            log.warning(
                "live runtime: cpu affinity for backend %s not verified: %s",
                backend, exc,
            )
            return
        self.applied_cpu_affinity = mask
        log.info("live runtime: cpu affinity %#x for backend %s", mask, backend)

    def unload_model(self) -> dict:
        return self._request("unload_model", {})

    def begin(
        self, stream_id: str, language: str, context_right: int | None = None
    ) -> dict:
        params: dict = {"stream": stream_id, "language": language}
        # Truthiness is deliberate: 0 and None both omit the field, which the
        # runtime treats identically (absent -> R=0). Only a positive trained
        # value crosses the wire.
        if context_right:
            params["context_right"] = int(context_right)
        return self._request("begin", params)

    def feed(self, stream_id: str, pcm16: np.ndarray) -> dict:
        samples = np.asarray(pcm16, dtype="<i2").reshape(-1)
        encoded = base64.b64encode(samples.tobytes()).decode("ascii")
        return self._request("feed", {"stream": stream_id, "pcm16": encoded})

    def finalize(self, stream_id: str) -> dict:
        return self._request("finalize", {"stream": stream_id})

    def supports_offline(self) -> bool:
        return "offline" in self.hello().get("capabilities", [])

    def offline_begin(self, language: str = "") -> dict:
        return self._request("offline_begin", {"language": language or ""})

    def offline_feed(self, pcm16: np.ndarray) -> dict:
        samples = np.asarray(pcm16, dtype="<i2").reshape(-1)
        encoded = base64.b64encode(samples.tobytes()).decode("ascii")
        return self._request("offline_feed", {"pcm16": encoded})

    def offline_run(self, *, duration_seconds: float) -> dict:
        timeout = max(RESPONSE_TIMEOUT_SECONDS, float(duration_seconds) * 2.0 + 30.0)
        return self._request("offline_run", {}, timeout=timeout)

    def close(self, *, force: bool = False) -> None:
        process = self._process
        if process is None:
            return
        if process.poll() is None and not force:
            try:
                self._request("shutdown", {}, timeout=5.0)
            except Exception:  # noqa: BLE001
                force = True
        self._process = None
        self._hello_result = None
        if process.poll() is None:
            try:
                process.kill() if force else process.terminate()
            except OSError:
                pass
        self._fail_pending("live runtime closed")

    def shutdown(self) -> None:
        self.close()


_CLIENT: LiveRuntimeClient | None = None
_CLIENT_LOCK = threading.Lock()


def get_live_runtime_client() -> LiveRuntimeClient:
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is not None and _CLIENT._retired:
            process = _CLIENT._process
            if process is None or process.poll() is not None:
                # An affinity-failure cleanup can retire the shared client
                # before its child exits. Only replace it after exit, so a
                # subsequent recording can recover without competing workers.
                _CLIENT = None
        if _CLIENT is None:
            _CLIENT = LiveRuntimeClient(
                cpu_affinity=default_cpu_affinity(),
                gpu_affinity=default_gpu_affinity(),
                strict_cpu_affinity=False,
            )
        return _CLIENT


def shutdown_live_runtime_client() -> None:
    global _CLIENT
    with _CLIENT_LOCK:
        client, _CLIENT = _CLIENT, None
    if client is not None:
        client.shutdown()


def retire_live_runtime_client(client: LiveRuntimeClient | None = None) -> None:
    """Permanently retire one recording's client; its late cleanup stays isolated."""
    global _CLIENT
    with _CLIENT_LOCK:
        target = client if client is not None else _CLIENT
        if target is _CLIENT:
            _CLIENT = None
    if target is not None:
        target._retired = True
        target.close(force=True)
