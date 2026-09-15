from pathlib import Path

import pytest

from credentials import (
    TOKEN_NAMES,
    activate_tokens,
    current_tokens,
    delete_token,
    save_tokens,
)


def test_save_tokens_persists_and_activates(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    for name in TOKEN_NAMES:
        monkeypatch.delenv(name, raising=False)

    save_tokens(
        ' gsk_value ',
        ' hf_value ',
        path=env,
        openrouter_api_key=' sk-or-value ',
        custom_api_key=' local-secret ',
        cerebras_api_key=' csk-value ',
    )

    assert current_tokens() == {
        'GROQ_API_KEY': 'gsk_value',
        'HF_TOKEN': 'hf_value',
        'OPENROUTER_API_KEY': 'sk-or-value',
        'CUSTOM_API_KEY': 'local-secret',
        'CEREBRAS_API_KEY': 'csk-value',
    }
    content = env.read_text(encoding='utf-8')
    assert 'GROQ_API_KEY=' in content
    assert 'HF_TOKEN=' in content
    assert 'OPENROUTER_API_KEY=' in content
    assert 'CUSTOM_API_KEY=' in content
    assert 'CEREBRAS_API_KEY=' in content


def test_activate_tokens_rolls_back_on_failure(monkeypatch):
    import credentials

    class FailingEnvironment(dict):
        fail_once = True

        def __setitem__(self, key, value):
            if key == 'HF_TOKEN' and self.fail_once:
                self.fail_once = False
                raise OSError('environment update failed')
            super().__setitem__(key, value)

    environment = FailingEnvironment({
        'GROQ_API_KEY': 'old-groq',
        'HF_TOKEN': 'old-hf',
        'OPENROUTER_API_KEY': 'old-openrouter',
        'CUSTOM_API_KEY': 'old-custom',
    })
    monkeypatch.setattr(credentials.os, 'environ', environment)

    with pytest.raises(OSError, match='environment update failed'):
        activate_tokens('new-groq', 'new-hf', 'new-openrouter', 'new-custom')

    assert environment == {
        'GROQ_API_KEY': 'old-groq',
        'HF_TOKEN': 'old-hf',
        'OPENROUTER_API_KEY': 'old-openrouter',
        'CUSTOM_API_KEY': 'old-custom',
    }


def test_delete_token_removes_from_env(tmp_path, monkeypatch):
    import config as config_mod

    env = tmp_path / '.env'
    env.write_text(
        'GROQ_API_KEY=groqval\nHF_TOKEN=hfval\nOPENROUTER_API_KEY=orval\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(config_mod, 'ENV_FILE', env)
    monkeypatch.setattr('credentials.ENV_FILE', env)
    monkeypatch.setenv('GROQ_API_KEY', 'groqval')
    monkeypatch.setenv('HF_TOKEN', 'hfval')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'orval')

    from credentials import delete_token, current_tokens

    delete_token('GROQ_API_KEY')
    assert current_tokens()['GROQ_API_KEY'] == ''
    content = env.read_text(encoding='utf-8')
    assert 'GROQ_API_KEY=groqval' not in content
    # HF token must remain untouched
    assert 'HF_TOKEN=hfval' in content
    # Atomic write leaves no .tmp behind on success.
    assert not (tmp_path / '.env.tmp').exists()


def test_delete_token_is_atomic_and_keeps_others(tmp_path, monkeypatch):
    """delete_token renames a sibling .env.tmp onto .env (atomic clobber-safety).

    Pins backlog item 1.7: a half-written .env must never wipe the other tokens.
    The temp file lives in the same directory as .env (same-volume rename).
    """
    import config as config_mod

    env = tmp_path / '.env'
    env.write_text(
        'GROQ_API_KEY=groqval\nHF_TOKEN=hfval\nCUSTOM_API_KEY=customval\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(config_mod, 'ENV_FILE', env)
    monkeypatch.setattr('credentials.ENV_FILE', env)

    seen_tmp_parents: list[Path] = []
    real_replace = Path.replace

    def spy_replace(self: Path, other: Path) -> Path:
        seen_tmp_parents.append(self.parent)
        return real_replace(self, other)

    monkeypatch.setattr(Path, 'replace', spy_replace)

    from credentials import delete_token

    delete_token('GROQ_API_KEY')

    content = env.read_text(encoding='utf-8')
    assert 'GROQ_API_KEY=groqval' not in content
    assert 'HF_TOKEN=hfval' in content
    assert 'CUSTOM_API_KEY=customval' in content
    # Temp was a sibling of .env.
    assert seen_tmp_parents == [tmp_path]
    assert not (tmp_path / '.env.tmp').exists()


def test_delete_token_cleans_tmp_and_preserves_original_on_failure(
    tmp_path, monkeypatch
):
    """If the rename fails, .env.tmp is removed and the original .env is intact."""
    import config as config_mod

    env = tmp_path / '.env'
    env.write_text(
        'GROQ_API_KEY=groqval\nHF_TOKEN=hfval\nCUSTOM_API_KEY=customval\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(config_mod, 'ENV_FILE', env)
    monkeypatch.setattr('credentials.ENV_FILE', env)

    def boom(self: Path, other: Path) -> Path:
        raise OSError('rename refused')

    monkeypatch.setattr(Path, 'replace', boom)

    from credentials import delete_token

    with pytest.raises(OSError, match='rename refused'):
        delete_token('GROQ_API_KEY')

    # Original .env is untouched: all three tokens still present.
    content = env.read_text(encoding='utf-8')
    assert 'GROQ_API_KEY=groqval' in content
    assert 'HF_TOKEN=hfval' in content
    assert 'CUSTOM_API_KEY=customval' in content
    assert not (tmp_path / '.env.tmp').exists()
