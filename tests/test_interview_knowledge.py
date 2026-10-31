from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

from analysis import knowledge as kb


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
