"""Requirement context pack: print one requirement brief instead of whole registers.

Usage:
    python tools/req.py APP-006 [APP-007 ...]   # brief per requirement
    python tools/req.py --list                  # all requirement ids
    python tools/req.py --check                 # validate register links (exit 1 on drift)

Reads only docs/requirements/PRODUCT_REQUIREMENTS.md,
docs/requirements/ACCEPTANCE_CRITERIA.md, docs/testing/TRACEABILITY.md, and
docs/testing/MANUAL_SCENARIOS.md. Stdlib only; no index, no cache.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

REQUIREMENTS_REL = "docs/requirements/PRODUCT_REQUIREMENTS.md"
ACCEPTANCE_REL = "docs/requirements/ACCEPTANCE_CRITERIA.md"
TRACEABILITY_REL = "docs/testing/TRACEABILITY.md"
SCENARIOS_REL = "docs/testing/MANUAL_SCENARIOS.md"

REGISTERS = {REQUIREMENTS_REL, ACCEPTANCE_REL, TRACEABILITY_REL, SCENARIOS_REL}

ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
AC_ID_RE = re.compile(r"\bAC-[A-Z][A-Z0-9]*-\d+\b")
TC_ID_RE = re.compile(r"\bTC-[A-Z][A-Z0-9]*-\d+\b")
AC_HEAD_RE = re.compile(r"^###\s+(AC-[A-Z][A-Z0-9]*-\d+)\s+[—-]\s+(.*)$")
COVERS_RE = re.compile(r"\*\*Covers:\*\*\s*(.+)")

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_MENTIONS = 20
MAX_LIST_TEXT = 90

USAGE = "usage: python tools/req.py <ID> [ID ...] | --list | --check"


def _read(root: Path, rel: str) -> str:
    path = root / rel
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _cells(line: str) -> list[str] | None:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def load_requirements(root: Path) -> list[dict]:
    """Rows of both requirement tables, in file order: {id, priority, text}."""
    rows: list[dict] = []
    for line in _read(root, REQUIREMENTS_REL).splitlines():
        cells = _cells(line)
        if not cells or not ID_RE.match(cells[0] or ""):
            continue
        if len(cells) >= 3:
            rows.append({"id": cells[0], "priority": cells[1], "text": " | ".join(cells[2:])})
        else:
            rows.append({"id": cells[0], "priority": "", "text": cells[1] if len(cells) > 1 else ""})
    return rows


def load_acceptance(root: Path) -> list[dict]:
    """Acceptance blocks: {id, title, covers: [ids], body: [lines]}."""
    blocks: list[dict] = []
    current: dict | None = None
    for line in _read(root, ACCEPTANCE_REL).splitlines():
        head = AC_HEAD_RE.match(line.strip())
        if head:
            current = {"id": head.group(1), "title": head.group(2).strip(), "covers": [], "body": []}
            blocks.append(current)
            continue
        if line.startswith("## ") and not line.startswith("###"):
            current = None
            continue
        if current is None:
            continue
        covers = COVERS_RE.search(line)
        if covers:
            current["covers"] = [
                covered
                for covered in (x.strip().rstrip(".") for x in covers.group(1).split(","))
                if ID_RE.match(covered)
            ]
            continue
        if line.strip():
            current["body"].append(line.rstrip())
    return blocks


def load_traceability(root: Path) -> list[dict]:
    """Rows: {requirements, criteria, cases, status}."""
    rows: list[dict] = []
    for line in _read(root, TRACEABILITY_REL).splitlines():
        cells = _cells(line)
        if not cells or len(cells) < 4:
            continue
        requirements = [x.strip() for x in cells[0].split(",") if ID_RE.match(x.strip())]
        if not requirements:
            continue
        rows.append({
            "requirements": requirements,
            "criteria": AC_ID_RE.findall(cells[1]),
            "cases": TC_ID_RE.findall(cells[2]),
            "status": cells[3],
        })
    return rows


def load_scenarios(root: Path) -> dict[str, str]:
    """Manual scenario rows by TC id."""
    rows: dict[str, str] = {}
    for line in _read(root, SCENARIOS_REL).splitlines():
        cells = _cells(line)
        if not cells or not TC_ID_RE.fullmatch(cells[0] or ""):
            continue
        rows[cells[0]] = line.strip()
    return rows


def find_mentions(root: Path, req_id: str) -> list[str]:
    """Files outside the registers that contain the id."""
    candidates = list(root.glob("*.md"))
    for sub in ("docs", "tests", "frontend/tests"):
        base = root / sub
        if base.is_dir():
            candidates.extend(base.rglob("*"))
    mentions: list[str] = []
    for path in sorted(candidates):
        if not path.is_file() or path.suffix not in {".md", ".py", ".mjs"}:
            continue
        rel = path.relative_to(root).as_posix()
        if rel in REGISTERS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if req_id in text:
            mentions.append(rel)
            if len(mentions) >= MAX_MENTIONS:
                break
    return mentions


def build_brief(root: Path, req_id: str) -> str | None:
    """Compact context pack for one requirement, or None when unknown."""
    requirement = next((r for r in load_requirements(root) if r["id"] == req_id), None)
    if requirement is None:
        return None
    acceptance = [a for a in load_acceptance(root) if req_id in a["covers"]]
    trace_rows = [t for t in load_traceability(root) if req_id in t["requirements"]]
    scenarios = load_scenarios(root)

    lines = [f"REQUIREMENT {requirement['id']} [{requirement['priority'] or '-'}]", f"  {requirement['text']}", ""]
    lines.append("ACCEPTANCE CRITERIA")
    if acceptance:
        for ac in acceptance:
            lines.append(f"  {ac['id']} - {ac['title']}")
            lines.extend(f"    {body}" for body in ac["body"])
    else:
        lines.append("  (no acceptance criteria reference this requirement)")
    lines.append("")
    lines.append("TRACEABILITY")
    if trace_rows:
        for row in trace_rows:
            lines.append(
                "  criteria: %s | cases: %s | %s"
                % (", ".join(row["criteria"]) or "-", ", ".join(row["cases"]) or "-", row["status"])
            )
    else:
        lines.append("  (missing from traceability)")
    lines.append("")
    lines.append("MANUAL SCENARIOS")
    case_ids: list[str] = []
    for row in trace_rows:
        for case_id in row["cases"]:
            if case_id not in case_ids:
                case_ids.append(case_id)
    if case_ids:
        for case_id in case_ids:
            lines.append(f"  {case_id}: {scenarios.get(case_id, '(missing)')}")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("MENTIONS")
    mentions = find_mentions(root, req_id)
    lines.extend(f"  {rel}" for rel in mentions) if mentions else lines.append("  (none)")
    return "\n".join(lines)


def format_list(root: Path) -> str:
    lines = []
    for req in load_requirements(root):
        text = " ".join(req["text"].split())
        if len(text) > MAX_LIST_TEXT:
            text = text[: MAX_LIST_TEXT - 3] + "..."
        lines.append(f"{req['id']:8s} {req['priority'] or '-':3s} {text}")
    return "\n".join(lines)


def check(root: Path) -> list[str]:
    """Structural drift problems across the four registers ([] == healthy)."""
    requirements = load_requirements(root)
    acceptance = load_acceptance(root)
    traceability = load_traceability(root)
    scenarios = load_scenarios(root)

    problems: list[str] = []
    req_ids = {r["id"] for r in requirements}
    ac_ids = {a["id"] for a in acceptance}

    for kind, counter in (
        ("requirement", Counter(r["id"] for r in requirements)),
        ("acceptance criterion", Counter(a["id"] for a in acceptance)),
        ("manual scenario", Counter(s for s in scenarios)),
    ):
        for item_id, count in counter.items():
            if count > 1:
                problems.append(f"duplicate {kind} id {item_id} ({count} rows)")

    for ac in acceptance:
        for covered in ac["covers"]:
            if covered not in req_ids:
                problems.append(f"{ac['id']} covers unknown requirement {covered}")

    traced_ids: set[str] = set()
    for row in traceability:
        for req_id in row["requirements"]:
            traced_ids.add(req_id)
            if req_id not in req_ids:
                problems.append(f"traceability row references unknown requirement {req_id}")
        for ac_id in row["criteria"]:
            if ac_id not in ac_ids:
                problems.append(f"traceability row references unknown acceptance criterion {ac_id}")
        for case_id in row["cases"]:
            if case_id not in scenarios:
                problems.append(f"traceability row references unknown manual scenario {case_id}")

    for req_id in sorted(req_ids - traced_ids):
        problems.append(f"requirement {req_id} is missing from traceability")
    return problems


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    repo = Path(root) if root is not None else REPO_ROOT
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    if argv[0] == "--list":
        print(format_list(repo))
        return 0
    if argv[0] == "--check":
        problems = check(repo)
        for problem in problems:
            print(f"FAIL: {problem}")
        if problems:
            return 1
        print(
            "OK: %d requirements, %d acceptance criteria, %d manual scenarios"
            % (len(load_requirements(repo)), len(load_acceptance(repo)), len(load_scenarios(repo)))
        )
        return 0
    failed = False
    for req_id in argv:
        brief = build_brief(repo, req_id.upper())
        if brief is None:
            print(f"unknown requirement: {req_id}", file=sys.stderr)
            failed = True
            continue
        if argv.index(req_id) > 0:
            print()
        print(brief)
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
