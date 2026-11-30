"""Write the backend admission decisions the frontend tests mount with.

``frontend/tests/fixtures/admission.json`` maps a named work state (idle,
recording, saving, ...) to the exact ``admission`` payload the bridge sends in
that state, so component tests disable controls from real backend decisions
instead of a hand copy of the table. ``tests/test_admission_fixture.py`` fails
when the file is stale; regenerate with:

    .venv\\Scripts\\python.exe tools/admission_fixture.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "frontend" / "tests" / "fixtures" / "admission.json"

# Named states the page can be in; ``save_error`` keeps the frozen session.
STATES = {
    "idle": {},
    "recording": {"capturing": True},
    "saving": {"capturing": True, "saving": True},
    "save_error": {"capturing": True},
    "transcribing": {"transcribing": True},
    # The previous meeting's final pass: Start defers it (REC-006).
    "post_stop": {"transcribing": True, "transcription_kind": "post_stop"},
    # Improve over the open meeting: summary and questions may still run.
    "improving": {"transcribing": True, "transcription_kind": "improve", "results_on_old_text": True},
    # A deferred pass of meeting_old runs while another meeting is open.
    "deferring": {"deferring": True, "deferred_stems": frozenset({"meeting_old"})},
    "batch": {"batch": True},
    "setup": {"setup": True},
    "analyzing": {"analyzing": True},
    "asking": {"asking": True},
}


def build() -> dict:
    sys.path.insert(0, str(ROOT))
    from gui.webapi.admission import Action, AdmissionState, admit

    out = {}
    for name, flags in STATES.items():
        state = AdmissionState(**flags)
        out[name] = {
            "rev": 0,
            "actions": {a.value: admit(a, state).payload() for a in Action},
            "pending_save_stems": sorted(state.pending_save_stems),
            "busy_stems": sorted(state.busy_stems),
            "deferred_stems": sorted(state.deferred_stems),
        }
    return out


def render() -> str:
    return json.dumps(build(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_bytes(render().encode("utf-8"))
    print(f"wrote {FIXTURE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
