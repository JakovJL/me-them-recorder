"""Replay saved Interview requests through the current question focus.

Usage:
    python tools/interview_replay.py <stem> [--out-dir DIR] [--json]
    python tools/interview_replay.py <stem> --send --provider custom \\
        --model MODEL --base-url http://localhost:1234/v1 [--api-key KEY]
    python tools/interview_replay.py <stem> --send --provider openrouter --model MODEL

The dry run (default) reads ``<stem>.interview.json`` and, for every saved
suggestion, rebuilds the committed speech archived at that moment
(``segments_count``), treats a captured question that the committed speech
does not contain as the gray tail it was, and prints the focus block the
current code builds (interviewer speech, gray tail, relation, hint) next to
what was captured then. It never touches the network.

``--send`` re-runs Quick for each request through the chosen provider and
prints the question the model resolved and its answer. It sends the saved
conversation and the saved preparation to that provider: run it only on the
owner's explicit decision. Keys for OpenRouter/Groq/Cerebras come from the
project ``.env``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_KEY_ENV = {
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "custom": "CUSTOM_API_KEY",
}


def _segments(raw: list) -> list:
    from transcribe.types import Segment

    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        out.append(Segment(
            float(item.get("start") or 0.0),
            float(item.get("end") or 0.0),
            str(item.get("text") or ""),
            speaker=str(item.get("speaker") or "unknown"),
        ))
    return out


def replay_cases(stem: str, out_dir: Path) -> list[dict]:
    """One case per saved suggestion: its frozen speech and rebuilt focus."""
    from analysis.interview import select_focus
    from output import load_interview_session

    session = load_interview_session(stem, out_dir=out_dir)
    if session is None:
        raise SystemExit(f"no Interview session for {stem!r} in {out_dir}")
    segments = _segments(session.get("segments") or [])
    history = [entry for entry in session.get("history") or [] if isinstance(entry, dict)]
    cases = []
    for index, entry in enumerate(history):
        try:
            count = int(entry.get("segments_count"))
        except (TypeError, ValueError):
            count = len(segments)
        committed = segments[: max(0, count)]
        captured = str(entry.get("question") or "").strip()
        committed_hint = select_focus(committed).hint
        frozen = list(committed)
        if captured and captured not in committed_hint:
            try:
                start = float(entry.get("snapshot_end") or 0.0)
            except (TypeError, ValueError):
                start = 0.0
            frozen.append(SimpleNamespace(
                start=start, end=start, source_start=start, text=captured,
                speaker="them", provisional=True,
            ))
        focus = select_focus(frozen)
        cases.append({
            "index": index + 1,
            "request_id": entry.get("request_id"),
            "tier": entry.get("tier", ""),
            "captured_question": captured,
            "saved_resolved_question": str(entry.get("resolved_question") or ""),
            "focus": {
                "interviewer": focus.interviewer,
                "tail": focus.tail,
                "related": focus.related,
                "hint": focus.hint,
            },
            "segments": frozen,
            "history": history[:index],
            "profile": session.get("profile") or {},
        })
    return cases


def _send(case: dict, args: argparse.Namespace) -> dict:
    import os

    from analysis.interview import generate_interview_answer
    from credentials import load_tokens

    load_tokens()
    key = args.api_key or os.environ.get(_KEY_ENV[args.provider], "")
    return generate_interview_answer(
        case["segments"], case["profile"], case["history"], "",
        provider=args.provider, model=args.model, api_key=key,
        base_url=args.base_url or "", tier="quick",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stem")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--json", action="store_true", help="print one JSON object per case")
    parser.add_argument("--send", action="store_true", help="re-run Quick through a provider")
    parser.add_argument("--provider", choices=sorted(_KEY_ENV), default="custom")
    parser.add_argument("--model", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--api-key", default="")
    args = parser.parse_args(argv)
    if args.out_dir is None:
        from config import OUTPUT_DIR

        args.out_dir = OUTPUT_DIR
    for case in replay_cases(args.stem, args.out_dir):
        printable = {key: value for key, value in case.items()
                     if key not in ("segments", "history", "profile")}
        if args.send:
            try:
                result = _send(case, args)
                printable["replay"] = {
                    "resolved_question": result.get("resolved_question", ""),
                    "answer": result.get("answer", ""),
                    "model": result.get("model", ""),
                }
            except Exception as exc:  # noqa: BLE001 - report and continue
                printable["replay"] = {"error": str(exc)}
        if args.json:
            print(json.dumps(printable, ensure_ascii=False))
            continue
        focus = printable["focus"]
        print(f"#{printable['index']} request={printable['request_id']} tier={printable['tier']}")
        print(f"  captured:    {printable['captured_question']}")
        print(f"  interviewer: {focus['interviewer']}")
        print(f"  gray tail:   {focus['tail']}  (related={focus['related']})")
        print(f"  hint:        {focus['hint']}")
        if printable["saved_resolved_question"]:
            print(f"  saved resolved: {printable['saved_resolved_question']}")
        if "replay" in printable:
            print(f"  replay: {json.dumps(printable['replay'], ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
