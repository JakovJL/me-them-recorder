from credentials import mask_token, save_tokens, delete_token, current_tokens


def test_mask_token_empty():
    assert mask_token('') == ''


def test_mask_token_masks_middle():
    assert mask_token('gsk_abcdefghaB3x') == 'gsk_••••aB3x'


def test_delete_token_removes_from_env(tmp_path, monkeypatch):
    import config as config_mod

    env = tmp_path / '.env'
    env.write_text('GROQ_API_KEY=groqval\nHF_TOKEN=hfval\n', encoding='utf-8')
    monkeypatch.setattr(config_mod, 'ENV_FILE', env)
    monkeypatch.setattr('credentials.ENV_FILE', env)
    monkeypatch.setenv('GROQ_API_KEY', 'groqval')
    monkeypatch.setenv('HF_TOKEN', 'hfval')

    from credentials import delete_token, current_tokens

    delete_token('GROQ_API_KEY')
    assert current_tokens()['GROQ_API_KEY'] == ''
    content = env.read_text(encoding='utf-8')
    assert 'GROQ_API_KEY=groqval' not in content
    # HF token must remain untouched
    assert 'HF_TOKEN=hfval' in content
