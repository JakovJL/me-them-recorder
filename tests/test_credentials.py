from __future__ import annotations

import os

from credentials import load_tokens, save_tokens


def test_tokens_roundtrip_through_env_file(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)

    save_tokens("gsk_test", "hf_test", path=path)
    assert os.environ["GROQ_API_KEY"] == "gsk_test"
    assert os.environ["HF_TOKEN"] == "hf_test"
    assert "gsk_test" in path.read_text(encoding="utf-8")

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    load_tokens(path=path)
    assert os.environ["GROQ_API_KEY"] == "gsk_test"
    assert os.environ["HF_TOKEN"] == "hf_test"
