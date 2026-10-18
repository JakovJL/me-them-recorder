import os
from pathlib import Path

import pytest

from credentials import (
    TOKEN_NAMES,
    activate_tokens,
    current_tokens,
    custom_profile_key,
    delete_token,
    is_custom_profile_token,
    load_tokens,
    save_tokens,
    write_token,
)


def test_write_token_replaces_one_variable_atomically(tmp_path, monkeypatch):
    """One profile key is written without touching the other tokens."""
    env = tmp_path / '.env'
    env.write_text(
        'GROQ_API_KEY="gsk_kept"\nCUSTOM_API_KEY="legacy"\n',
        encoding='utf-8',
    )
    monkeypatch.setattr('credentials.ENV_FILE', env)
    monkeypatch.setenv('CUSTOM_API_KEY_LOCAL', 'old-value')
    monkeypatch.setenv('CUSTOM_API_KEY', 'legacy')

    write_token('CUSTOM_API_KEY_LOCAL', ' new-value ')

    content = env.read_text(encoding='utf-8')
    assert 'CUSTOM_API_KEY_LOCAL="new-value"' in content
    assert 'GROQ_API_KEY="gsk_kept"' in content
    assert 'CUSTOM_API_KEY="legacy"' in content
    assert current_tokens()['CUSTOM_API_KEY'] == 'legacy'
    import os

    assert os.environ['CUSTOM_API_KEY_LOCAL'] == 'new-value'
    # Atomic: the sibling temp file never survives a successful write.
    assert not (tmp_path / '.env.tmp').exists()

    # A second write replaces the line instead of appending a duplicate.
    write_token('CUSTOM_API_KEY_LOCAL', 'rotated')
    content = env.read_text(encoding='utf-8')
    assert content.count('CUSTOM_API_KEY_LOCAL=') == 1

    # An empty value removes the variable from both places.
    write_token('CUSTOM_API_KEY_LOCAL', '')
    assert 'CUSTOM_API_KEY_LOCAL' not in env.read_text(encoding='utf-8')
    assert os.environ.get('CUSTOM_API_KEY_LOCAL') is None


def test_delete_token_accepts_a_profile_variable(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text(
        'CUSTOM_API_KEY="legacy"\nCUSTOM_API_KEY_LOCAL="profile"\n',
        encoding='utf-8',
    )
    monkeypatch.setattr('credentials.ENV_FILE', env)
    monkeypatch.setenv('CUSTOM_API_KEY_LOCAL', 'profile')

    delete_token('CUSTOM_API_KEY_LOCAL')

    content = env.read_text(encoding='utf-8')
    assert 'CUSTOM_API_KEY_LOCAL' not in content
    # The legacy single slot is a different variable and stays untouched.
    assert 'CUSTOM_API_KEY="legacy"' in content


def test_custom_profile_key_reads_the_profiles_own_variable(monkeypatch):
    monkeypatch.setenv('CUSTOM_API_KEY_LOCAL', 'per-profile')
    monkeypatch.setenv('CUSTOM_API_KEY', 'legacy')

    assert custom_profile_key(
        {'id': 'LOCAL', 'key_env': 'CUSTOM_API_KEY_LOCAL'}
    ) == 'per-profile'
    # A migrated profile still reads the historical single slot.
    assert custom_profile_key({'id': 'CUSTOM', 'key_env': 'CUSTOM_API_KEY'}) == 'legacy'
    # No key_env at all derives the canonical name.
    assert custom_profile_key({'id': 'LOCAL'}) == 'per-profile'
    assert custom_profile_key({'id': 'OTHER'}) == ''
    assert custom_profile_key({}) == ''


def test_is_custom_profile_token_recognizes_profile_names():
    assert is_custom_profile_token('CUSTOM_API_KEY_LOCAL')
    assert not is_custom_profile_token('CUSTOM_API_KEY')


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
    monkeypatch.setenv('GROQ_API_KEY', 'groqval')
    monkeypatch.setenv('HF_TOKEN', 'hfval')

    seen_tmp_parents: list[Path] = []
    real_replace = Path.replace

    def spy_replace(self: Path, other: Path) -> Path:
        seen_tmp_parents.append(self.parent)
        return real_replace(self, other)

    monkeypatch.setattr(Path, 'replace', spy_replace)

    from credentials import current_tokens, delete_token

    delete_token('GROQ_API_KEY')

    assert current_tokens()['GROQ_API_KEY'] == ''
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


def test_load_tokens_reads_file_and_preserves_existing_environment(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text(
        'GROQ_API_KEY="gsk_from-file"\nHF_TOKEN=hf_plain\nCUSTOM_API_KEY="ignored"\n',
        encoding='utf-8',
    )
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.delenv('HF_TOKEN', raising=False)
    monkeypatch.setenv('CUSTOM_API_KEY', 'already-set')

    load_tokens(env)

    assert os.environ['GROQ_API_KEY'] == 'gsk_from-file'
    assert os.environ['HF_TOKEN'] == 'hf_plain'
    # override=False: an explicitly set variable is never replaced by the file.
    assert os.environ['CUSTOM_API_KEY'] == 'already-set'


def test_load_tokens_defaults_to_the_module_env_file(tmp_path, monkeypatch):
    env = tmp_path / '.env'
    env.write_text('GROQ_API_KEY=from-default-path\n', encoding='utf-8')
    monkeypatch.setattr('credentials.ENV_FILE', env)
    monkeypatch.delenv('GROQ_API_KEY', raising=False)

    load_tokens()

    assert os.environ['GROQ_API_KEY'] == 'from-default-path'


def test_load_tokens_missing_file_is_a_no_op(tmp_path, monkeypatch):
    monkeypatch.delenv('GROQ_API_KEY', raising=False)

    load_tokens(tmp_path / 'absent.env')

    assert os.environ.get('GROQ_API_KEY') is None
