"""The frontend admission fixture matches the backend table."""

from tools.admission_fixture import FIXTURE, render


def test_frontend_fixture_is_current():
    assert FIXTURE.read_text(encoding="utf-8") == render(), (
        "frontend/tests/fixtures/admission.json is stale; run "
        "tools/admission_fixture.py"
    )
