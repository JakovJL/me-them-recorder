"""Suite isolation: bridge tests must never write into the real ``output/``.

``output.py`` writers default ``out_dir`` to ``OUTPUT_DIR`` captured at import
time, and the bridge auto-save paths (``_auto_save_draft``,
``_auto_save_transcript``, ``save_outputs``, analysis autosave) call them
without an explicit directory. Unprotected tests therefore dropped
pseudo-meetings (``meeting``, ``meeting_x``, ``rec_2``, ``meeting_left``) with
their ``.meta.json``/``.analysis.json`` sidecars into the developer's real
history; the conftest guard redirects every writer to a per-test directory.
"""
from __future__ import annotations

import queue
import threading

import config
from settings import Settings
from transcribe.types import Segment


def _draft_api() -> "object":
    import gui.web_api as web_api

    api = web_api.WebApi.__new__(web_api.WebApi)
    api.settings = Settings(delete_wav_after=True)
    api._events = queue.Queue()
    api._output_lock = threading.Lock()
    api._transcribe_state_lock = threading.Lock()
    api._last_segments = [Segment(0, 1, "draft", speaker="me")]
    api._last_stem = "isolation_probe"
    api._last_wavs = {"me": "probe_me.opus"}
    api._them_name = ""
    api._meeting_title = ""
    api._question_history = []
    api._emit_meeting_history = lambda: None
    return api


def test_interview_session_writer_defaults_to_isolated_output(isolated_output_dir):
    import output as output_module

    session = {
        "profile": {"cv_text": "", "position": "Dev",
                    "instructions": "", "language": "auto"},
        "segments": [
            {"start": 0.0, "end": 1.0, "speaker": "them",
             "speaker_name": None, "speaker_id": None,
             "text": "How?", "confidence": None, "language": None}
        ],
        "history": [
            {"question": "Q?", "answer": "A", "details": "",
             "model": "m", "usage": None, "created_at": "t",
             "segments_count": 1, "snapshot_end": 1.0}
        ],
    }
    # No explicit out_dir: the conftest guard must redirect the default.
    path = output_module.write_interview_session("isolation_interview", session)

    assert path.is_file()
    assert path.parent == isolated_output_dir
    assert (isolated_output_dir / "isolation_interview.interview.json").is_file()
    assert not (config.RESOURCE_DIR / "output" / "isolation_interview.interview.json").exists()


def test_bridge_draft_save_never_writes_real_output(isolated_output_dir):
    api = _draft_api()

    api._auto_save_draft(lambda kind, payload: None)

    assert (isolated_output_dir / "isolation_probe.json").is_file()
    assert (isolated_output_dir / "isolation_probe.txt").is_file()
    assert not (config.RESOURCE_DIR / "output" / "isolation_probe.json").exists()
    assert not (config.RESOURCE_DIR / "output" / "isolation_probe.txt").exists()


def test_bridge_root_output_dir_is_isolated(isolated_output_dir):
    """Mixins read ``gui.web_api.OUTPUT_DIR``, bound at import (BUG-048)."""
    import gui.web_api as web_api

    assert web_api.OUTPUT_DIR == isolated_output_dir


def test_bridge_save_outputs_never_writes_real_output(isolated_output_dir):
    api = _draft_api()
    api._last_transcript_is_draft = False
    api._transcribing = False
    api.session = None

    result = api.save_outputs(delete_wav=False, title="Probe")

    assert result["ok"] is True
    assert (isolated_output_dir / "isolation_probe.json").is_file()
    assert (isolated_output_dir / "isolation_probe.meta.json").is_file()
    assert not (config.RESOURCE_DIR / "output" / "isolation_probe.json").exists()
    assert not (config.RESOURCE_DIR / "output" / "isolation_probe.meta.json").exists()
