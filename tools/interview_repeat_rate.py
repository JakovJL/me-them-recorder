"""Measure how often an Interview suggestion repeats an earlier one's wording.

Reads saved sidecars (``output/*.interview.json``) and compares each suggestion's
own text (a Full continuation's story, else the answer plus details) with the
text of EARLIER requests in the same session. A same-request Quick is skipped on
purpose (a continuing Full builds on it), and so is any earlier entry that
answers almost the same question (a re-ask is not a reused example).

An entry counts as a repeat when at least ``--threshold`` of its 5-word runs
appear in one earlier entry. The control repeats the same test against the same
number of entries drawn from OTHER sessions, i.e. the natural reuse of the same
CV stories; a repeat rate near the control is noise.

Local files only, no provider calls. Use it before and after a change to what
the Interview prompt carries from earlier suggestions (the hint-trimming spec of
2026-11-05, now in ``docs/archive/README.md`` and git history)::

    python tools/interview_repeat_rate.py output
    python tools/interview_repeat_rate.py output --since 2026-11-06
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import re
import sys

NGRAM = 5
SAME_QUESTION = 0.5
MIN_WORDS = 8


def own_text(entry: dict) -> str:
    """The part of a suggestion this entry added (a Full story, else the answer)."""
    if "continuation" in entry:
        base = str(entry.get("continuation") or "")
    else:
        answer = entry.get("answer")
        base = answer if isinstance(answer, str) else str((answer or {}).get("answer") or "")
    return (base + "\n" + str(entry.get("details") or "")).replace("**", "").strip()


def words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def ngrams(tokens: list[str]) -> set[tuple[str, ...]]:
    return {tuple(tokens[i:i + NGRAM]) for i in range(len(tokens) - NGRAM + 1)}


def load(root: str, since: float) -> list[dict]:
    sessions = []
    for path in sorted(glob.glob(os.path.join(root, "*.interview.json"))):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        entries = []
        for entry in data.get("history") or []:
            text = own_text(entry)
            tokens = words(text)
            created = float(entry.get("created_at") or 0)
            if len(tokens) < MIN_WORDS or created < since:
                continue
            entries.append({
                "tier": entry.get("tier") or "legacy",
                "request": int(entry.get("request_id") or 0),
                "created": created,
                "question": set(words(str(entry.get("resolved_question") or entry.get("question") or ""))),
                "grams": ngrams(tokens),
            })
        entries.sort(key=lambda item: item["created"])
        if len(entries) >= 2:
            sessions.append({"name": os.path.basename(path).replace(".interview.json", ""), "entries": entries})
    return sessions


def best_share(new: dict, earlier: list[dict]) -> float:
    """Highest share of ``new``'s 5-word runs found in one comparable earlier entry."""
    best = 0.0
    for old in earlier:
        union = new["question"] | old["question"]
        if union and len(new["question"] & old["question"]) / len(union) >= SAME_QUESTION:
            continue
        if new["grams"]:
            best = max(best, len(new["grams"] & old["grams"]) / len(new["grams"]))
    return best


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("root", nargs="?", default="output", help="folder with *.interview.json (default: output)")
    parser.add_argument("--threshold", type=float, default=0.25, help="repeat when this share of 5-word runs is shared")
    parser.add_argument("--since", default="", help="only suggestions created on/after YYYY-MM-DD")
    args = parser.parse_args()
    since = 0.0
    if args.since:
        import datetime
        since = datetime.datetime.strptime(args.since, "%Y-%m-%d").timestamp()

    sessions = load(args.root, since)
    rng = random.Random(7)
    rows = []
    by_tier: dict[str, list[int]] = {}
    total = repeats = control_repeats = 0
    for session in sessions:
        entries = session["entries"]
        pool = [e for other in sessions if other is not session for e in other["entries"]]
        compared = hits = control_hits = 0
        for index, entry in enumerate(entries):
            earlier = [e for e in entries[:index] if not entry["request"] or e["request"] != entry["request"]]
            if not earlier:
                continue
            compared += 1
            hit = best_share(entry, earlier) >= args.threshold
            hits += hit
            tier = by_tier.setdefault(entry["tier"], [0, 0])
            tier[0] += 1
            tier[1] += hit
            control = rng.sample(pool, min(len(earlier), len(pool)))
            control_hits += best_share(entry, control) >= args.threshold
        if compared:
            rows.append((session["name"], len(entries), compared, hits, control_hits))
            total += compared
            repeats += hits
            control_repeats += control_hits
    if not total:
        print("nothing to compare (need sessions with at least two suggestions)")
        return 1
    print(f"sessions: {len(rows)}   suggestions compared: {total}   threshold: {args.threshold:.0%} of 5-word runs")
    print(f"{'session':34} {'entries':>7} {'compared':>8} {'repeats':>7} {'repeat':>7} {'control':>8}")
    for name, count, compared, hits, control_hits in rows:
        print(f"{name:34} {count:7d} {compared:8d} {hits:7d} {100 * hits / compared:6.0f}% {100 * control_hits / compared:7.0f}%")
    print()
    print(f"OVERALL repeat {100 * repeats / total:.1f}% ({repeats}/{total})   control {100 * control_repeats / total:.1f}%")
    for tier, (count, hits) in sorted(by_tier.items()):
        print(f"  {tier:7} compared {count:4d}  repeat {100 * hits / count:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
