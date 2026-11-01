"""Tests for tools/req.py — the requirement context-pack CLI."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_tool():
    spec = importlib.util.spec_from_file_location("req_tool", ROOT / "tools" / "req.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


req_tool = _load_tool()


PRODUCT = """# Product requirements

## Functional requirements

| ID | Priority | Requirement |
|---|---:|---|
| APP-001 | P1 | The window hides to the tray. |
| APP-002 | P2 | Full screen toggle lives beside minimize/close. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | **Data safety:** nothing is deleted on failure. |
"""

ACCEPTANCE = """# Acceptance criteria

## Area

### AC-APP-001 — Tray

**Covers:** APP-001, NFR-001.

- **Given** work is active
- **Then** hiding keeps it running.

### AC-APP-002 — Full screen

**Covers:** APP-002.

- **When** the toggle is used
- **Then** the window fills the screen.
"""

TRACEABILITY = """# Traceability

| Requirement | Acceptance criteria | Manual cases | Automation status |
|---|---|---|---|
| APP-001, NFR-001 | AC-APP-001 | TC-APP-001 | Automated: tray tests |
| APP-002 | AC-APP-002 | TC-APP-002 | Target: bridge tests |
"""

SCENARIOS = """# Manual test cases

| ID | Preconditions | Steps | Expected result |
|---|---|---|---|
| TC-APP-001 | Work active | Hide, restore | Work continues. |
| TC-APP-002 | Window open | Press the toggle | Window fills the screen. |
"""

SPEC = """# Full screen design

Requirements: APP-002.
"""


def make_repo(tmp_path: Path) -> Path:
    (tmp_path / "docs" / "requirements").mkdir(parents=True)
    (tmp_path / "docs" / "testing").mkdir(parents=True)
    (tmp_path / "docs" / "superpowers" / "specs").mkdir(parents=True)
    (tmp_path / "docs" / "requirements" / "PRODUCT_REQUIREMENTS.md").write_text(PRODUCT, encoding="utf-8")
    (tmp_path / "docs" / "requirements" / "ACCEPTANCE_CRITERIA.md").write_text(ACCEPTANCE, encoding="utf-8")
    (tmp_path / "docs" / "testing" / "TRACEABILITY.md").write_text(TRACEABILITY, encoding="utf-8")
    (tmp_path / "docs" / "testing" / "MANUAL_SCENARIOS.md").write_text(SCENARIOS, encoding="utf-8")
    (tmp_path / "docs" / "superpowers" / "specs" / "2026-01-01-fullscreen.md").write_text(SPEC, encoding="utf-8")
    return tmp_path


def test_load_requirements_parses_priority_and_plain_tables(tmp_path):
    root = make_repo(tmp_path)
    reqs = {r["id"]: r for r in req_tool.load_requirements(root)}
    assert set(reqs) == {"APP-001", "APP-002", "NFR-001"}
    assert reqs["APP-002"]["priority"] == "P2"
    assert "beside minimize/close" in reqs["APP-002"]["text"]
    assert reqs["NFR-001"]["priority"] == ""
    assert "Data safety" in reqs["NFR-001"]["text"]


def test_brief_contains_requirement_criteria_traceability_and_scenario(tmp_path):
    root = make_repo(tmp_path)
    brief = req_tool.build_brief(root, "APP-002")
    assert "APP-002" in brief
    assert "Full screen toggle lives beside minimize/close." in brief
    assert "AC-APP-002" in brief
    assert "the window fills the screen" in brief
    assert "Target: bridge tests" in brief
    assert "TC-APP-002" in brief


def test_brief_lists_mentions_outside_the_registers(tmp_path):
    root = make_repo(tmp_path)
    brief = req_tool.build_brief(root, "APP-002")
    assert "docs/superpowers/specs/2026-01-01-fullscreen.md" in brief
    assert "PRODUCT_REQUIREMENTS.md" not in brief.split("MENTIONS")[-1]


def test_brief_for_unknown_id_returns_none(tmp_path):
    root = make_repo(tmp_path)
    assert req_tool.build_brief(root, "APP-999") is None


def test_check_passes_on_consistent_registers(tmp_path, capsys):
    root = make_repo(tmp_path)
    assert req_tool.check(root) == []
    assert req_tool.main(["--check"], root=root) == 0
    assert "OK" in capsys.readouterr().out


def test_check_flags_broken_covers_and_unknown_case(tmp_path):
    root = make_repo(tmp_path)
    acceptance = root / "docs" / "requirements" / "ACCEPTANCE_CRITERIA.md"
    acceptance.write_text(
        ACCEPTANCE.replace("**Covers:** APP-002.", "**Covers:** APP-777."),
        encoding="utf-8",
    )
    traceability = root / "docs" / "testing" / "TRACEABILITY.md"
    traceability.write_text(
        TRACEABILITY.replace("TC-APP-002", "TC-APP-999"),
        encoding="utf-8",
    )
    problems = req_tool.check(root)
    assert any("APP-777" in p for p in problems)
    assert any("TC-APP-999" in p for p in problems)
    assert req_tool.main(["--check"], root=root) == 1


def test_check_flags_duplicate_ids_and_requirement_missing_from_traceability(tmp_path):
    root = make_repo(tmp_path)
    product = root / "docs" / "requirements" / "PRODUCT_REQUIREMENTS.md"
    product.write_text(
        PRODUCT.replace(
            "| APP-001 | P1 | The window hides to the tray. |",
            "| APP-001 | P1 | The window hides to the tray. |\n"
            "| APP-001 | P1 | Duplicate row. |\n"
            "| APP-003 | P1 | Not in traceability. |",
        ),
        encoding="utf-8",
    )
    problems = req_tool.check(root)
    assert any("duplicate" in p.lower() and "APP-001" in p for p in problems)
    assert any("APP-003" in p for p in problems)


def test_list_prints_ids_with_priority(tmp_path, capsys):
    root = make_repo(tmp_path)
    assert req_tool.main(["--list"], root=root) == 0
    out = capsys.readouterr().out
    assert "APP-002" in out and "P2" in out
    assert "NFR-001" in out


@pytest.mark.parametrize(
    ("req_id", "ac_id", "case_ids"),
    [
        ("APP-006", "AC-APP-004", ("TC-APP-003",)),
        ("INT-015", "AC-INT-015", ("TC-INT-020", "TC-INT-021", "TC-INT-022", "TC-INT-023")),
    ],
)
def test_real_repository_brief_and_check(req_id, ac_id, case_ids):
    brief = req_tool.build_brief(ROOT, req_id)
    assert brief is not None
    assert ac_id in brief
    assert all(case_id in brief for case_id in case_ids)
    assert req_tool.check(ROOT) == []
