from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from analysis import knowledge as kb
from analysis import core, interview


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _store(tmp_path: Path, index: str = "- [CV](cv.md)", content: str = "My CV"):
    _write(tmp_path / "index.md", index)
    _write(tmp_path / "cv.md", content)
    return kb.KnowledgeStore(str(tmp_path))


def _advance_mtime(path: Path) -> None:
    stamp = path.stat()
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))


@pytest.mark.parametrize("bullet", ["-", "*", "+", "1.", "12."])
def test_parse_markdown_list_bullets(bullet):
    entries = kb.parse_index(f"{bullet} [Project](projects/app.md): architecture, tests")
    assert len(entries) == 1
    entry = entries[0]
    assert (entry.title, entry.path, entry.notes, entry.legacy) == (
        "Project", "projects/app.md", "architecture, tests", False,
    )


def test_parse_link_without_notes_and_link_inside_list_item():
    entries = kb.parse_index("- [CV](cv.md)\n- See [Project](app.txt): release")
    assert [(e.title, e.path, e.notes) for e in entries] == [
        ("CV", "cv.md", ""), ("Project", "app.txt", "release"),
    ]


@pytest.mark.parametrize("line", [
    "Introduction (intro.md)", "- Introduction (intro.md)",
    "* Introduction (intro.md)", "+ Introduction (intro.md)",
    "1. Introduction (intro.md)", "Introduction (short) (intro.txt)",
])
def test_parse_legacy_format(line):
    entry, = kb.parse_index(line)
    assert entry.legacy is True
    assert entry.path in {"intro.md", "intro.txt"}
    assert entry.title.startswith("Introduction")


def test_parse_ignores_headings_paragraphs_and_list_text_without_a_link():
    text = "# About me\n## Projects\n### Details\nA paragraph.\n- Plain text\n[CV](cv.md)"
    assert kb.parse_index(text) == []


def test_parse_is_pure_and_accepts_bom_crlf(monkeypatch):
    def no_read(*args, **kwargs):
        pytest.fail("The parser must not access the filesystem")

    monkeypatch.setattr(kb, "open", no_read, raising=False)
    entry, = kb.parse_index("\ufeff- [Резюме](cv.md): опыт\r\n")
    assert (entry.title, entry.notes) == ("Резюме", "опыт")


def test_selector_text_preserves_context_and_replaces_only_ready_entries(tmp_path):
    text = (
        "# My knowledge\n\nI am a QA engineer.\n## Projects\n"
        "- [CV](cv.md): experience\n- Text without a link\n"
        "- [Missing](missing.md)\n### More\nIntroduction (intro.txt)\n"
    )
    store = _store(tmp_path, text)
    _write(tmp_path / "intro.txt", "Introduction")
    index = store.load_index()
    assert index.status == "ok"
    assert [(e.id, e.status) for e in index.entries] == [(1, "ok"), (None, "missing"), (2, "ok")]
    assert index.selector_text == (
        "# My knowledge\n\nI am a QA engineer.\n## Projects\n"
        "[1] CV: experience\n- Text without a link\n### More\n[2] Introduction\n"
    )


def test_duplicate_paths_keep_the_first_entry_and_contiguous_ids(tmp_path):
    store = _store(tmp_path, (
        "- [First](cv.md)\n- [Duplicate](./cv.md)\n"
        "- [Encoded duplicate](%63v.md)\n- [Other](intro.txt)"
    ))
    _write(tmp_path / "intro.txt", "Introduction")
    index = store.load_index()
    assert [(e.id, e.status) for e in index.entries] == [
        (1, "ok"), (None, "duplicate"), (None, "duplicate"), (2, "ok"),
    ]
    assert "Duplicate" not in index.selector_text
    assert "[2] Other" in index.selector_text


@pytest.mark.parametrize(("path", "status"), [
    ("C:/private/cv.md", "outside"), (r"C:\private\cv.md", "outside"),
    ("C:cv.md", "outside"), ("/private/cv.md", "outside"),
    (r"\\server\share\cv.md", "outside"),
    ("http://example.com/cv.md", "outside"),
    ("https://example.com/cv.md", "outside"), ("file:///private/cv.md", "outside"),
    ("mailto:cv.md", "outside"), ("#experience", "unsupported"),
    ("../outside.md", "outside"), (r"..\outside.md", "outside"),
    ("%2e%2e%2foutside.md", "outside"), ("%43%3a%5cprivate%5ccv.md", "outside"),
    ("paper.pdf", "unsupported"), ("index.md", "unsupported"),
    ("./index.md", "unsupported"), ("%00cv.md", "unsupported"),
])
def test_rejected_paths_are_reported_and_never_exposed_to_selector(tmp_path, path, status):
    store = _store(tmp_path, f"- [Rejected]({path})\n- [CV](cv.md)")
    index = store.load_index()
    assert index.entries[0].status == status
    assert index.entries[0].id is None
    assert index.entries[1].id == 1
    assert index.selector_text == "[1] CV"
    assert kb.report(index)["problems"][0]["status"] == status


def test_absolute_native_path_is_outside_even_when_it_points_inside(tmp_path):
    store = _store(tmp_path, f"- [Absolute]({(tmp_path / 'cv.md').as_posix()})")
    assert store.load_index().entries[0].status == "outside"


def test_url_escapes_backslashes_and_internal_dotdot_are_normalized(tmp_path):
    store = _store(tmp_path, (
        r"- [Project](projects\my%20app.md): details" + "\n"
        "- [CV](projects/../cv.md)"
    ))
    _write(tmp_path / "projects" / "my app.md", "App")
    index = store.load_index()
    assert [(e.path, e.status) for e in index.entries] == [
        ("projects/my app.md", "ok"), ("cv.md", "ok"),
    ]
    assert store.read(index.entries[0]).content == "App"


@pytest.mark.parametrize("link", ["../../Theory/note%20file.md", r"..\..\Theory\note%20file.md"])
def test_obsidian_profile_index_reads_shared_vault_materials(tmp_path, link):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    _write(vault / "Theory" / "note file.md", "Shared theory")
    store = _store(vault / "ForCV" / "Position", f"- [Theory]({link})")
    entry, = store.load_index().entries
    assert entry.status == "ok"
    assert store.read(entry).content == "Shared theory"


def test_obsidian_profile_index_still_rejects_escape_outside_vault(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    _write(tmp_path / "private.md", "Outside the vault")
    store = _store(vault / "ForCV" / "Position", "- [Private](../../../private.md)")
    entry, = store.load_index().entries
    assert entry.status == "outside"


def test_obsidian_materials_boundary_uses_the_nearest_vault(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / "ForCV" / ".obsidian").mkdir(parents=True)
    _write(vault / "Theory" / "note.md", "Outside the nested vault")
    store = _store(vault / "ForCV" / "Position", "- [Outer](../../Theory/note.md)")
    assert store.load_index().entries[0].status == "outside"


def test_obsidian_materials_boundary_does_not_expand_mid_store(tmp_path):
    vault = tmp_path / "vault"
    _write(vault / "Theory" / "note.md", "Shared")
    store = _store(vault / "ForCV" / "Position", "- [Theory](../../Theory/note.md)")
    (vault / ".obsidian").mkdir()
    assert store.load_index().entries[0].status == "outside"
    assert kb.KnowledgeStore(store.dir).load_index().entries[0].status == "ok"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction check")
def test_obsidian_materials_junction_cannot_escape_vault(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    _write(tmp_path / "private" / "note.md", "Private")
    store = _store(vault / "ForCV" / "Position", "- [Private](../../Theory/note.md)")
    result = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(vault / "Theory"), str(tmp_path / "private")],
        capture_output=True, check=False,
    )
    if result.returncode:
        pytest.skip("This host cannot create a directory junction")
    assert store.load_index().entries[0].status == "outside"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction check")
def test_obsidian_index_directory_retarget_cannot_read_outside_vault(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    _store(vault / "profile")
    _store(tmp_path / "private")
    alias = vault / "selected"
    def junction(target):
        result = subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(alias), str(target)],
            capture_output=True, check=False,
        )
        if result.returncode:
            pytest.skip("This host cannot create a directory junction")
    junction(vault / "profile")
    store = kb.KnowledgeStore(alias)
    alias.rmdir()  # Remove only the junction, preserving its target.
    junction(tmp_path / "private")
    real_open = open
    def guarded_open(path, *args, **kwargs):
        assert not str(path).startswith(str(tmp_path / "private")), "Read escaped the frozen vault"
        return real_open(path, *args, **kwargs)
    monkeypatch.setattr(kb, "open", guarded_open, raising=False)
    assert store.load_index().status == "missing_index"


def test_link_path_with_balanced_parentheses(tmp_path):
    store = _store(tmp_path, "- [CV](cv (2026).md): latest")
    _write(tmp_path / "cv (2026).md", "Latest CV")
    entry, = store.load_index().entries
    assert (entry.path, entry.status, entry.notes) == ("cv (2026).md", "ok", "latest")


@pytest.mark.parametrize(("link", "filename"), [
    ("cv%2520final.md", "cv%20final.md"), ("cv%23final.md", "cv#final.md"),
])
def test_decoded_filenames_are_not_decoded_again_when_reading(tmp_path, link, filename):
    store = _store(tmp_path, f"- [Precise file]({link})")
    _write(tmp_path / filename, "The indexed file")
    _write(tmp_path / "cv final.md", "A different file")
    index = store.load_index()
    entry, = index.entries
    assert (entry.path, entry.status) == (filename, "ok")
    assert store.read(entry).content == "The indexed file"


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")


@pytest.mark.parametrize("directory_link", [False, True])
def test_realpath_rejects_symlinks_outside_folder(tmp_path, directory_link):
    root = tmp_path / "kb"
    store = _store(root, "- [Secret](link/secret.md)" if directory_link else "- [Secret](secret.md)")
    outside = tmp_path / "kb-other"
    _write(outside / "secret.md", "Must not be read")
    _symlink(root / "link" if directory_link else root / "secret.md",
             outside if directory_link else outside / "secret.md")
    assert store.load_index().entries[0].status == "outside"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction check")
def test_realpath_rejects_windows_junction_outside_folder(tmp_path):
    root = tmp_path / "kb"
    store = _store(root, "- [Secret](link/secret.md)")
    outside = tmp_path / "kb-other"
    _write(outside / "secret.md", "Must not be read")
    result = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(root / "link"), str(outside)],
        capture_output=True, check=False,
    )
    if result.returncode:
        pytest.skip("This host cannot create a directory junction")
    assert store.load_index().entries[0].status == "outside"


def test_read_rechecks_symlink_destination_after_selection(tmp_path):
    root = tmp_path / "kb"
    store = _store(root, "- [Linked](linked.md)")
    _write(root / "inside.md", "Safe")
    _write(tmp_path / "outside.md", "Private")
    link = root / "linked.md"
    _symlink(link, root / "inside.md")
    entry, = store.load_index().entries
    assert entry.status == "ok"
    link.unlink()
    _symlink(link, tmp_path / "outside.md")
    dropped = store.read(entry)
    assert isinstance(dropped, kb.DropReason)
    assert dropped.reason == "outside"


@pytest.mark.parametrize(("text", "expected"), [
    ("", 0), ("\ufeffПривет 🌍\r\n", 9),
    (" A\t\r\nB ", 6), ("e\u0301👩\u200d💻", 5),
    ("\ufeff\ufeffЯ", 2), ("A\rB", 3),
])
def test_character_count_uses_normalized_python_length(text, expected):
    assert kb.count_chars(text) == expected


def test_file_content_is_whole_normalized_and_hashed_without_stripping_spaces(tmp_path):
    text = "  Резюме 🌍\r\n\tEnd \r\n"
    normalized = text.replace("\r\n", "\n")
    store = _store(tmp_path, content="\ufeff" + text)
    entry, = store.load_index().entries
    content = store.read(entry)
    assert isinstance(content, kb.FileContent)
    assert content.content == normalized
    assert content.chars == entry.chars == len(normalized)
    assert content.sha256 == hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    assert content.mtime == entry.mtime
    assert content.mtime.endswith("Z")


@pytest.mark.parametrize(("chars", "status"), [(15_000, "ok"), (15_001, "too_large")])
def test_file_size_boundary_includes_bom_crlf_normalization(tmp_path, chars, status):
    text = "\ufeff" + "ЯЯ\r\n" * 5_000 + ("Я" if chars > 15_000 else "")
    store = _store(tmp_path, content=text)
    index = store.load_index()
    entry, = index.entries
    assert (entry.status, entry.chars) == (status, chars)
    result = store.read(entry)
    if status == "ok":
        assert result.content == "ЯЯ\n" * 5_000
    else:
        assert index.selector_text == ""
        assert isinstance(result, kb.DropReason)
        assert (result.reason, result.chars) == ("too_large", chars)
        assert kb.report(index)["problems"][0]["chars"] == chars


@pytest.mark.parametrize(("chars", "status"), [(32_000, "ok"), (32_001, "index_too_large")])
def test_index_size_boundary_uses_normalized_chars_and_never_clips(tmp_path, chars, status):
    prefix = "- [CV](cv.md)\n"
    normalized = prefix + "Я" * (chars - len(prefix))
    store = _store(tmp_path, "\ufeff" + normalized.replace("\n", "\r\n"))
    index = store.load_index()
    assert (index.status, index.chars) == (status, chars)
    assert index.sha256 == hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    if status == "index_too_large":
        assert index.entries == []
        assert index.selector_text == ""
        assert kb.report(index)["problems"][0]["status"] == status


def test_entry_limit_keeps_first_200_and_reports_the_omitted_count(tmp_path):
    lines = []
    for number in range(203):
        name = f"file-{number}.md"
        lines.append(f"- [File {number}]({name})")
        _write(tmp_path / name, str(number))
    _write(tmp_path / "index.md", "\n".join(lines))
    index = kb.KnowledgeStore(str(tmp_path)).load_index()
    assert len(index.entries) == 200
    assert [e.id for e in index.entries] == list(range(1, 201))
    assert "[200] File 199" in index.selector_text
    assert "File 200" not in index.selector_text
    result = kb.report(index)
    assert result["summary"]["ok"] == 200
    assert result["summary"]["over_limit"] == 3
    assert result["summary"]["problems"] == 3


@pytest.mark.parametrize(("payload", "status"), [
    ("Резюме".encode("cp1251"), "not_utf8"), (b"", "empty"),
    (b" \t\r\n ", "empty"), (b"\xef\xbb\xbf", "empty"),
])
def test_unusable_file_has_a_status_and_no_selector_entry(tmp_path, payload, status):
    store = _store(tmp_path)
    (tmp_path / "cv.md").write_bytes(payload)
    index = store.load_index()
    assert index.status == "no_entries"
    assert index.entries[0].status == status
    assert index.entries[0].id is None
    assert index.selector_text == ""
    assert kb.report(index)["summary"][status] == 1


def test_non_utf8_index_disables_base_and_reports_status(tmp_path):
    store = _store(tmp_path)
    (tmp_path / "index.md").write_bytes("Резюме (cv.md)".encode("cp1251"))
    index = store.load_index()
    assert index.status == "index_not_utf8"
    assert index.entries == []
    assert index.selector_text == ""
    assert kb.report(index)["index_exists"] is True


@pytest.mark.parametrize("case", ["disabled", "missing_dir", "missing_index", "no_entries"])
def test_index_availability_statuses(tmp_path, case):
    if case == "disabled":
        store = kb.KnowledgeStore("")
    elif case == "missing_dir":
        store = kb.KnowledgeStore(str(tmp_path / "absent"))
    elif case == "missing_index":
        store = kb.KnowledgeStore(str(tmp_path))
    else:
        _write(tmp_path / "index.md", "# No files yet\n")
        store = kb.KnowledgeStore(str(tmp_path))
    index = store.load_index()
    assert index.status == case
    assert index.entries == []
    result = kb.report(index)
    assert result["status"] == case
    assert result["summary"]["ok"] == 0
    assert result["summary"]["problems"] == (0 if case == "disabled" else 1)
    assert result["index_exists"] == (case == "no_entries")


def test_check_report_is_serializable_and_legacy_is_only_a_hint(tmp_path):
    store = _store(tmp_path, "CV (cv.md)\n- [Lost](lost.txt)\n- [Again](cv.md)")
    result = kb.report(store.load_index())
    assert result["dir"] == str(tmp_path)
    assert result["index_exists"] is True
    assert result["index_chars"] == len("CV (cv.md)\n- [Lost](lost.txt)\n- [Again](cv.md)")
    assert result["summary"] == {
        "ok": 1, "problems": 2, "legacy_format": 1, "missing": 1, "duplicate": 1,
    }
    assert [(p["path"], p["title"], p["status"]) for p in result["problems"]] == [
        ("cv.md", "CV", "legacy_format"), ("lost.txt", "Lost", "missing"),
        ("cv.md", "Again", "duplicate"),
    ]
    assert result["entries"][0]["status"] == "ok"
    assert "My CV" not in json.dumps(result)


def test_unchanged_files_and_index_are_served_from_cache_without_open(tmp_path, monkeypatch):
    store = _store(tmp_path)
    first = store.load_index()
    before = store.read(first.entries[0])

    def no_read(*args, **kwargs):
        pytest.fail("An unchanged index/file must not be opened again")

    monkeypatch.setattr(kb, "open", no_read, raising=False)
    assert store.load_index() == first
    assert store.read(first.entries[0]) == before


@pytest.mark.parametrize("change", ["mtime", "size"])
def test_changed_file_is_reread_for_either_cache_key_component(tmp_path, change):
    store = _store(tmp_path, content="Before")
    entry, = store.load_index().entries
    path = tmp_path / "cv.md"
    before = path.stat()
    replacement = "After!" if change == "mtime" else "A longer updated CV"
    _write(path, replacement)
    if change == "mtime":
        _advance_mtime(path)
    else:
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    content = store.read(entry)
    assert content.content == replacement
    assert content.sha256 == hashlib.sha256(replacement.encode("utf-8")).hexdigest()
    assert content.chars == len(replacement)


def test_atomic_edit_between_stat_and_open_keeps_matching_content_metadata(tmp_path, monkeypatch):
    store = _store(tmp_path)
    entry, = store.load_index().entries
    path = tmp_path / "cv.md"
    _advance_mtime(path)
    original_open = open
    replaced = False

    def edit_then_open(file, *args, **kwargs):
        nonlocal replaced
        if Path(file) == path and not replaced:
            replaced = True
            updated = tmp_path / "replacement.md"
            _write(updated, "The replacement CV")
            _advance_mtime(updated)
            updated.replace(path)
        return original_open(file, *args, **kwargs)

    monkeypatch.setattr(kb, "open", edit_then_open, raising=False)
    result = store.read(entry)
    assert result.content == "The replacement CV"
    assert result.mtime == store.load_index().entries[0].mtime


@pytest.mark.parametrize("suffix_size", [1, 8_192])
def test_crlf_at_a_read_boundary_is_counted_once(tmp_path, suffix_size):
    text = "Я" * 8_191 + "\r\n" + "x" * suffix_size
    store = _store(tmp_path, content=text)
    entry, = store.load_index().entries
    assert entry.chars == len(text.replace("\r\n", "\n"))
    if entry.status == "ok":
        assert store.read(entry).content == text.replace("\r\n", "\n")
    else:
        assert entry.status == "too_large"


@pytest.mark.parametrize("change", ["mtime", "size"])
def test_changed_index_is_reread_and_gets_a_new_hash(tmp_path, change):
    store = _store(tmp_path)
    first = store.load_index()
    path = tmp_path / "index.md"
    before = path.stat()
    text = "- [XX](cv.md)" if change == "mtime" else "- [Updated CV](cv.md)"
    _write(path, text)
    if change == "mtime":
        _advance_mtime(path)
    else:
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    second = store.load_index()
    assert second.sha256 != first.sha256
    assert second.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert second.selector_text == text.replace("- [", "[1] ").split("](cv.md)")[0]
    assert first.entries[0].title == "CV"


def test_reload_revalidates_files_even_when_index_is_unchanged(tmp_path):
    store = _store(tmp_path, content="x" * 15_001)
    first = store.load_index()
    assert first.entries[0].status == "too_large"
    _write(tmp_path / "cv.md", "Fixed CV")
    second = store.load_index()
    assert second.sha256 == first.sha256
    assert (second.status, second.entries[0].status, second.entries[0].chars) == ("ok", "ok", 8)
    assert first.entries[0].status == "too_large"


def test_deleted_file_is_dropped_even_when_cached_then_recovers(tmp_path):
    store = _store(tmp_path)
    entry, = store.load_index().entries
    (tmp_path / "cv.md").unlink()
    dropped = store.read(entry)
    assert isinstance(dropped, kb.DropReason)
    assert dropped.reason == "missing"
    assert store.load_index().entries[0].status == "missing"
    _write(tmp_path / "cv.md", "Restored")
    assert store.read(entry).content == "Restored"
    assert store.load_index().entries[0].status == "ok"


def test_deleted_index_does_not_leave_stale_selector_text(tmp_path):
    store = _store(tmp_path)
    store.load_index()
    (tmp_path / "index.md").unlink()
    index = store.load_index()
    assert (index.status, index.selector_text, index.entries) == ("missing_index", "", [])


def test_unreadable_file_is_dropped_without_reusing_cached_content(tmp_path, monkeypatch):
    store = _store(tmp_path)
    entry, = store.load_index().entries
    _advance_mtime(tmp_path / "cv.md")

    def denied(*args, **kwargs):
        raise PermissionError("Access denied")

    monkeypatch.setattr(kb, "open", denied, raising=False)
    dropped = store.read(entry)
    assert isinstance(dropped, kb.DropReason)
    assert dropped.reason == "unreadable"
    index = store.load_index()
    assert index.entries[0].status == "unreadable"
    assert "Access denied" not in json.dumps(kb.report(index))


# Selector requests never use a live provider or real preparation.


def _selection_index():
    entries = [
        kb.KnowledgeEntry(1, "cv.md", "CV", "experience", "ok"),
        kb.KnowledgeEntry(2, "projects/api.md", "API project", "testing", "ok"),
        kb.KnowledgeEntry(3, "intro.txt", "Introduction", "", "ok"),
        kb.KnowledgeEntry(4, "ci.md", "CI", "pipelines", "ok"),
        kb.KnowledgeEntry(5, "company.txt", "Company", "", "ok"),
        kb.KnowledgeEntry(None, "lost.md", "Missing material", "", "missing"),
    ]
    selector_text = (
        "# QA engineer\n[1] CV: experience\n[2] API project: testing\n"
        "[3] Introduction\n[4] CI: pipelines\n[5] Company"
    )
    return kb.KnowledgeIndex("synthetic-kb", "ok", "index-hash", 200, entries, selector_text)


@pytest.mark.parametrize(("raw", "selected", "status"), [
    ('{"files": [3, 1]}', [3, 1], "ok"),
    ('```json\n{"files": [2]}\n```', [2], "ok"),
    ('These files help:\n{"files": [2, 1]}\nDone.', [2, 1], "ok"),
    ('[3, 1]', [3, 1], "ok"),
    ('{"files": ["3", "[1]", " 2 "]}', [3, 1, 2], "ok"),
    ('{"files": ["projects/api.md", "intro.txt"]}', [2, 3], "ok"),
    ('{"files": ["api.md", "projects\\\\api.md"]}', [2], "ok"),
    ('{"files": ["./cv.md"]}', [1], "ok"),
    ('{"files": [1, "1", "[1]", "cv.md"]}', [1], "ok"),
    ('Broken {text}\n{"files": [4]}', [4], "ok"),
    ('{"files": [2]} {"files": [1]}', [2], "ok"),
    ('[]', [], "empty"), ('{"files": []}', [], "empty"),
    ('No JSON here', [], "unparsed"), ('', [], "unparsed"),
    ('{"files": [', [], "unparsed"), ('{}', [], "unparsed"),
    ('{"files": "1"}', [], "unparsed"), ('{"files": null}', [], "unparsed"),
    ('{"other": []} {"files": [1]}', [], "unparsed"),
])
def test_parse_selection_tolerates_response_forms(raw, selected, status):
    result = kb.parse_selection(raw, _selection_index())
    assert (result.selected, result.status, result.rejected) == (selected, status, [])


def test_parse_selection_reports_unknown_ids_paths_and_excess_in_order():
    result = kb.parse_selection(
        '{"files": [99, 3, "lost.md", 1, 2, 4, 4, 5]}', _selection_index(),
    )
    assert (result.status, result.selected) == ("ok", [3, 1, 2])
    assert result.rejected == [
        {"value": 99, "reason": "unknown_id"},
        {"value": "lost.md", "reason": "unknown_id"},
        {"value": 4, "reason": "over_limit"},
        {"value": 5, "reason": "over_limit"},
    ]


@pytest.mark.parametrize("value", [True, False, None, 1.0, -1, 0, {}, "../cv.md", "unknown.md", "[1"])
def test_parse_selection_rejects_non_ids_without_selecting_a_different_file(value):
    result = kb.parse_selection(json.dumps({"files": [value]}), _selection_index())
    assert (result.status, result.selected) == ("empty", [])
    assert result.rejected == [{"value": value, "reason": "unknown_id"}]


def test_parse_selection_accepts_unique_basename_but_rejects_ambiguous_basename():
    index = _selection_index()
    index.entries.extend([
        kb.KnowledgeEntry(6, "old/notes.md", "Old notes", "", "ok"),
        kb.KnowledgeEntry(7, "new/notes.md", "New notes", "", "ok"),
    ])
    result = kb.parse_selection('{"files": ["notes.md", "new/notes.md"]}', index)
    assert result.selected == [7]
    assert result.rejected == [{"value": "notes.md", "reason": "unknown_id"}]


def test_parse_selection_rejects_an_extremely_long_numeric_id_without_raising():
    value = "9" * 5_000
    result = kb.parse_selection(json.dumps({"files": [value, 1]}), _selection_index())
    assert result.selected == [1]
    assert result.rejected == [{"value": value, "reason": "unknown_id"}]


def test_parse_selection_handles_a_json_number_beyond_the_python_digit_limit():
    result = kb.parse_selection('{"files": [' + "9" * 5_000 + "]}", _selection_index())
    assert (result.status, result.selected) == ("unparsed", [])


def test_selector_prompt_snapshot_and_recent_inputs():
    messages = kb.build_selector_messages(
        _selection_index(), clarification="  How do you test APIs?  ",
        focus=interview.InterviewFocus("Ignored question", "ignored draft", True),
        recent=[
            {"resolved_question": "Too old", "kb_files": [3]},
            {"resolved_question": "About you?", "kb_files": [1], "answer": "Do not send this answer"},
            {"resolved_question": "Your API role?", "kb_files": ["projects/api.md", "lost.md"]},
        ],
    )
    assert messages == [
        {"role": "system", "content": (
            "Select knowledge files that help the candidate answer the current interviewer question. "
            "Return up to 3 entry numbers in descending order of usefulness. "
            "When the question is about the candidate's own work (projects, role, a case or bug they "
            "handled, tools they used, numbers, or experience missing from the CV), include the "
            "best-fitting file about the candidate's own experience together with any topic file. "
            "Return an empty list when no files are needed, including greetings, organizational "
            "questions and 'Do you have any questions for us?'. Do not select files just in case. "
            'Respond only with JSON, for example {"files": [3, 1]} or {"files": []}.'
        )},
        {"role": "user", "content": (
            "<index>\n# QA engineer\n[1] CV: experience\n[2] API project: testing\n"
            "[3] Introduction\n[4] CI: pipelines\n[5] Company\n</index>\n"
            "<question>\nHow do you test APIs?\n</question>\n"
            '<recent>\n[{"resolved_question": "About you?", "files": [1]}, '
            '{"resolved_question": "Your API role?", "files": [2]}]\n</recent>'
        )},
    ]


@pytest.mark.parametrize("related", [True, False])
def test_selector_uses_the_same_focus_block_as_answer_generation(related):
    focus = interview.InterviewFocus("How did you build", "your API tests?", related)
    messages = kb.build_selector_messages(_selection_index(), clarification="", focus=focus, recent=[])
    assert f"<question>\n{interview._focus_block(focus)}\n</question>" in messages[1]["content"]
    assert "Missing material" not in messages[1]["content"]
    assert "lost.md" not in messages[1]["content"]


def _selector_config(provider="custom", model="selector-primary"):
    return {
        "provider": provider, "model": model, "key": "synthetic-key",
        "base_url": "http://localhost:1234/v1", "options": {"allow_fallbacks": False},
    }


def _selector_response(raw='{"files": [2, 1]}', model="actual-model"):
    return {
        "model": model, "choices": [{"message": {"content": raw}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
    }


def _select(*, index=None, primary=None, fallback=None, cancel=None, timeout_s=20.0):
    return kb.select_files(
        index if index is not None else _selection_index(),
        clarification="API testing?", focus=interview.InterviewFocus(), recent=[],
        primary=primary if primary is not None else _selector_config(),
        fallback=fallback, cancel=cancel, timeout_s=timeout_s,
    )


@pytest.mark.parametrize(("provider", "model", "field", "value"), [
    ("openrouter", "provider/model", "reasoning", {"enabled": False}),
    ("custom", "custom-model", "thinking", {"type": "disabled"}),
    ("groq", "qwen/qwen3.8-27b", "reasoning_effort", "none"),
    ("groq", "openai/gpt-oss-20b", "reasoning_effort", "low"),
    ("cerebras", "gpt-oss-120b", "reasoning_effort", "low"),
])
def test_selector_uses_existing_streaming_transport_and_reasoning_off(monkeypatch, provider, model, field, value):
    import importlib

    transport = importlib.import_module("analysis.custom_api" if provider == "custom" else f"analysis.{provider}")
    seen = []
    external_cancel = threading.Event()
    config = _selector_config(provider, model)

    def request(payload, key, **kwargs):
        seen.append((payload, key, kwargs))
        assert kwargs["cancel"] is not external_cancel
        assert not kwargs["cancel"].is_set()
        kwargs["on_delta"]("content", '{"files": [2, 1]}')
        return _selector_response()

    def forbidden(*args, **kwargs):
        pytest.fail("Selector must not use adaptive validation or enabled-reasoning controls")

    monkeypatch.setattr(transport, "_request_json", request)
    monkeypatch.setattr(core, "_request_validated", forbidden)
    monkeypatch.setattr(interview, "_apply_reasoning_level", forbidden)
    result = _select(primary=config, cancel=external_cancel)
    assert (result.status, result.selected, result.provider, result.model) == ("ok", [2, 1], provider, "actual-model")
    assert result.fallback_used is False
    assert result.raw == '{"files": [2, 1]}'
    assert result.usage["prompt_tokens"] == 12
    assert result.usage["completion_tokens"] == 6
    assert result.latency_s >= 0
    assert len(seen) == 1
    payload, key, kwargs = seen[0]
    assert payload[field] == value
    assert "response_format" not in payload
    assert "max_tokens" not in payload
    assert payload["messages"] == result.messages
    assert payload["provider"] == config["options"]
    assert "synthetic-key" not in json.dumps(result.messages)
    assert key == "synthetic-key"
    assert set(kwargs) == ({"base_url", "on_delta", "cancel"} if provider == "custom" else {"on_delta", "cancel"})
    if provider == "custom":
        assert kwargs["base_url"] == config["base_url"]


def test_selector_preserves_raw_response_and_normalizes_text_parts(monkeypatch):
    from analysis import custom_api

    raw = '  ```json\n{"files": [3]}\n```\n'
    response = _selector_response(raw)
    response["choices"][0]["message"]["content"] = [{"type": "text", "text": raw}]
    monkeypatch.setattr(custom_api, "_request_json", lambda *args, **kwargs: response)
    result = _select()
    assert (result.status, result.raw, result.selected) == ("ok", raw, [3])


@pytest.mark.parametrize("status", ["disabled", "no_entries", "missing_index", "index_too_large"])
def test_selector_skips_transport_when_base_is_unavailable(monkeypatch, status):
    from analysis import custom_api

    def forbidden(*args, **kwargs):
        pytest.fail("An unavailable base must not call a provider")

    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    result = _select(index=kb.KnowledgeIndex("", status, "", 0, [], ""))
    assert result.status == ("disabled" if status == "disabled" else "no_entries")
    assert result.selected == []
    assert result.messages == []


@pytest.mark.parametrize("raw", ["No JSON here", '{"files": []}', '{"files": [999]}'])
def test_unparsed_or_empty_selection_never_retries_or_calls_reserve(monkeypatch, raw):
    from analysis import custom_api

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        return _selector_response(raw)

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(fallback=_selector_config(model="reserve"))
    assert result.status == ("unparsed" if raw == "No JSON here" else "empty")
    assert calls == ["selector-primary"]
    assert result.fallback_used is False
    assert result.raw == raw


def test_selector_calls_one_reserve_after_failure_before_content(monkeypatch):
    from analysis import custom_api

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        if len(calls) == 1:
            kwargs["on_delta"]("reasoning", "No answer content yet")
            raise RuntimeError("primary unavailable")
        return _selector_response('{"files": [3]}', model="reserve-actual")

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(fallback=_selector_config(model="reserve"))
    assert calls == ["selector-primary", "reserve"]
    assert (result.status, result.selected, result.model, result.fallback_used) == ("ok", [3], "reserve-actual", True)


def test_selector_can_fall_back_to_a_different_provider(monkeypatch):
    from analysis import groq, openrouter

    calls = []

    def primary(payload, key, **kwargs):
        calls.append("openrouter")
        raise RuntimeError("routing unavailable")

    def reserve(payload, key, **kwargs):
        calls.append("groq")
        assert payload["reasoning_effort"] == "none"
        return _selector_response()

    monkeypatch.setattr(openrouter, "_request_json", primary)
    monkeypatch.setattr(groq, "_request_json", reserve)
    result = _select(primary=_selector_config("openrouter", "provider/model"), fallback=_selector_config("groq", "qwen/qwen3.8-27b"))
    assert (result.status, result.provider, result.fallback_used) == ("ok", "groq", True)
    assert calls == ["openrouter", "groq"]


def test_selector_reserve_failure_returns_error_and_masks_configured_keys(monkeypatch):
    from analysis import custom_api

    calls = []
    primary = _selector_config()
    reserve = _selector_config(model="reserve")
    primary["key"], reserve["key"] = "personal-primary-token", "personal-reserve-token"

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        raise RuntimeError(f"Authorization: {key}; Bearer sk-privatekey123; URL?secret=value")

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(primary=primary, fallback=reserve)
    assert result.status == "error"
    assert result.selected == []
    assert result.error
    assert result.fallback_used is True
    assert calls == ["selector-primary", "reserve"]
    for secret in [primary["key"], reserve["key"], "sk-privatekey123", "secret=value"]:
        assert secret not in result.error


@pytest.mark.parametrize("reset_after_content", [False, True])
def test_selector_content_latch_survives_internal_stream_reset(monkeypatch, reset_after_content):
    from analysis import custom_api

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        kwargs["on_delta"]("content", '{"files": [')
        if reset_after_content:
            kwargs["on_delta"]("reset", "")
        raise RuntimeError("stream failed")

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(fallback=_selector_config(model="reserve"))
    assert result.status == "error"
    assert result.fallback_used is False
    assert calls == ["selector-primary"]
    if not reset_after_content:
        assert result.raw == '{"files": ['


@pytest.mark.parametrize("kind", ["privacy", "validation", "cancel", "timeout"])
def test_selector_never_starts_reserve_for_non_retryable_failures(monkeypatch, kind):
    from analysis import custom_api, openrouter

    calls = []
    errors = {
        "privacy": openrouter.AnalysisPrivacyError("data policy"),
        "validation": core.AnalysisResultError("invalid context"),
        "cancel": core.AnalysisCancelled(), "timeout": TimeoutError("provider timed out"),
    }

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        raise errors[kind]

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(fallback=_selector_config(model="reserve"))
    assert result.status == {"cancel": "cancelled", "timeout": "timeout"}.get(kind, "error")
    assert result.fallback_used is False
    assert calls == ["selector-primary"]


def test_selector_precancelled_request_never_calls_transport(monkeypatch):
    from analysis import custom_api

    external = threading.Event()
    external.set()

    def forbidden(*args, **kwargs):
        pytest.fail("Cancelled selector must not call a provider")

    monkeypatch.setattr(custom_api, "_request_json", forbidden)
    assert _select(cancel=external).status == "cancelled"


def test_selector_external_cancel_reaches_its_own_event(monkeypatch):
    from analysis import custom_api

    external = threading.Event()
    trigger = threading.Timer(0.03, external.set)
    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        assert kwargs["cancel"] is not external
        assert kwargs["cancel"].wait(1.0), "External cancellation was not forwarded"
        raise core.AnalysisCancelled()

    monkeypatch.setattr(custom_api, "_request_json", request)
    trigger.start()
    try:
        result = _select(cancel=external, fallback=_selector_config(model="reserve"))
    finally:
        trigger.cancel()
        trigger.join()
    assert result.status == "cancelled"
    assert result.latency_s < 1.0
    assert calls == ["selector-primary"]


def test_selector_checks_external_cancel_even_if_response_wins_the_poll_race(monkeypatch):
    from analysis import custom_api

    external = threading.Event()

    def request(payload, key, **kwargs):
        external.set()
        return _selector_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(cancel=external)
    assert (result.status, result.selected) == ("cancelled", [])


@pytest.mark.parametrize("phase", ["request", "backoff", "partial", "late_success"])
def test_selector_watchdog_cancels_request_and_backoff_without_reserve(monkeypatch, phase):
    from analysis import custom_api

    external = threading.Event()
    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        if phase == "backoff":
            core._interruptible_sleep(1.0, kwargs["cancel"])
        elif phase == "late_success":
            assert kwargs["cancel"].wait(1.0)
            return _selector_response()
        else:
            if phase == "partial":
                kwargs["on_delta"]("content", '{"files": [')
            assert kwargs["cancel"].wait(1.0), "Watchdog did not cancel the selector"
        raise core.AnalysisCancelled()

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(cancel=external, fallback=_selector_config(model="reserve"), timeout_s=0.1)
    assert (result.status, result.selected) == ("timeout", [])
    assert result.fallback_used is False
    assert result.latency_s < 1.0
    assert external.is_set() is False
    assert calls == ["selector-primary"]


def test_one_watchdog_covers_both_primary_and_reserve(monkeypatch):
    from analysis import custom_api

    timers = []
    original_timer = threading.Timer

    def tracked_timer(*args, **kwargs):
        timer = original_timer(*args, **kwargs)
        timers.append(timer)
        return timer

    calls = []

    def request(payload, key, **kwargs):
        calls.append(payload["model"])
        if len(calls) == 1:
            raise RuntimeError("primary unavailable")
        assert kwargs["cancel"].wait(1.0)
        raise core.AnalysisCancelled()

    monkeypatch.setattr(kb.threading, "Timer", tracked_timer)
    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(fallback=_selector_config(model="reserve"), timeout_s=0.1)
    assert (result.status, result.fallback_used) == ("timeout", True)
    assert calls == ["selector-primary", "reserve"]
    assert len(timers) == 1
    assert timers[0].finished.is_set()


@pytest.mark.parametrize("outcome", ["ok", "unparsed", "error"])
def test_selector_finally_cancels_timer_without_changing_external_event(monkeypatch, outcome):
    from analysis import custom_api

    external = threading.Event()
    owned_events = []

    def request(payload, key, **kwargs):
        owned_events.append(kwargs["cancel"])
        if outcome == "error":
            raise RuntimeError("unavailable")
        return _selector_response("No JSON" if outcome == "unparsed" else '{"files": [1]}')

    monkeypatch.setattr(custom_api, "_request_json", request)
    result = _select(cancel=external, timeout_s=0.1)
    assert result.status == outcome
    assert not owned_events[0].wait(0.15), "The completed request's timer still fired"
    assert external.is_set() is False


@pytest.mark.parametrize("first", ["timeout", "cancelled"])
def test_selector_keeps_the_first_stop_reason_when_both_sources_fire(monkeypatch, first):
    from analysis import custom_api

    external = threading.Event()

    def request(payload, key, **kwargs):
        if first == "cancelled":
            external.set()
        assert kwargs["cancel"].wait(1.0)
        if first == "timeout":
            external.set()
        else:
            threading.Event().wait(0.15)
        raise core.AnalysisCancelled()

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert _select(cancel=external, timeout_s=0.1).status == first


def test_selector_stops_forwarding_external_cancellation_after_completion(monkeypatch):
    from analysis import custom_api

    external = threading.Event()
    owned_events = []

    def request(payload, key, **kwargs):
        owned_events.append(kwargs["cancel"])
        return _selector_response()

    monkeypatch.setattr(custom_api, "_request_json", request)
    assert _select(cancel=external).status == "ok"
    external.set()
    assert not owned_events[0].wait(0.05)


@pytest.mark.parametrize(("provider", "label"), [
    ("openrouter", "OpenRouter"), ("groq", "Groq"),
    ("cerebras", "Cerebras"), ("custom", "Custom API"),
])
def test_shared_transport_resolver_preserves_provider_validation(monkeypatch, provider, label):
    import importlib

    module = importlib.import_module("analysis.custom_api" if provider == "custom" else f"analysis.{provider}")
    models = []

    def selected(model):
        models.append(model)
        return "resolved-model"

    monkeypatch.setattr(module, "_selected_model", selected)
    resolved = interview._resolve_interview_transport(
        f" {provider.upper()} ", "configured-model", "" if provider == "custom" else "key", "http://localhost:1234/v1",
    )
    assert resolved == (provider, module, "resolved-model", label)
    assert models == ["configured-model"]


@pytest.mark.parametrize("provider", ["openrouter", "groq", "cerebras"])
def test_shared_transport_resolver_keeps_missing_key_check_before_model_resolution(monkeypatch, provider):
    import importlib

    module = importlib.import_module(f"analysis.{provider}")

    def forbidden(*args, **kwargs):
        pytest.fail("Missing key must be rejected before resolving the model")

    monkeypatch.setattr(module, "_selected_model", forbidden)
    with pytest.raises(core.AnalysisError, match="Не указан ключ"):
        interview._resolve_interview_transport(provider, "m", " ", "")


def test_shared_transport_resolver_rejects_unknown_provider_and_invalid_custom_url():
    from analysis import custom_api

    with pytest.raises(core.AnalysisError, match="Неизвестный провайдер интервью"):
        interview._resolve_interview_transport("unknown", "m", "key", "")
    with pytest.raises(custom_api.CustomApiUrlError):
        interview._resolve_interview_transport("custom", "m", "", "not-a-url")
