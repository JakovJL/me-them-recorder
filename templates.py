"""Glossary template store: named, reusable term sets (templates.json).

Templates are deliberately separate from settings.json: they can be large
(many templates x ``MAX_TERMS`` entries) and change independently, while
settings.json is rewritten on every preference change. A standalone file is
also trivially shareable by copy/paste.

Missing or corrupt files load as an empty store and never raise, mirroring
``settings.load``; ``save_templates`` writes atomically (tmp + replace) and
propagates I/O failures to the caller so the API boundary can surface them.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from config import TEMPLATES_FILE
from transcribe.glossary import MAX_TERM_CHARS, MAX_VARIANTS, TemplateEntry, normalize_entries

log = logging.getLogger(__name__)

STORE_VERSION = 1
MAX_TEMPLATE_NAME_CHARS = 64


def empty_store() -> dict:
    """Return the canonical empty store (also the fallback on corrupt data)."""
    return {"version": STORE_VERSION, "templates": []}


def clean_template_name(raw: object) -> str:
    """Trim and collapse a template name, capped at the name bound.

    Public so the API layer can validate user input (an over-long name must
    be rejected, not silently truncated)."""
    if not isinstance(raw, str):
        return ""
    value = " ".join(raw.split())
    return value[:MAX_TEMPLATE_NAME_CHARS].strip()


def serialize_entries(entries: list[TemplateEntry]) -> list:
    """Collapse normalized entries to their on-disk form.

    An entry without variants serializes as a plain string — byte-identical to
    the legacy flat glossary format — while one with variants serializes as an
    object, keeping the file compact and readable. An entry excluded from the
    prompt always serializes as an object carrying ``"prompt": false`` (a
    plain string has nowhere to keep the flag); included entries never carry
    the key.
    """
    out: list = []
    for entry in entries:
        if not entry.prompt:
            item: object = {"term": entry.term}
            if entry.variants:
                item["variants"] = list(entry.variants)
            item["prompt"] = False
            out.append(item)
        elif entry.variants:
            out.append({"term": entry.term, "variants": list(entry.variants)})
        else:
            out.append(entry.term)
    return out


def normalize_store(raw: object) -> dict:
    """Sanitize an arbitrary loaded value into a valid store dict.

    Non-dict input, missing/invalid ``templates``, empty or duplicate names,
    and malformed entries are all dropped or defaulted; the result always has
    the canonical store shape. First occurrence wins for duplicate names.
    """
    if not isinstance(raw, dict):
        return empty_store()
    raw_templates = raw.get("templates")
    if not isinstance(raw_templates, list):
        return empty_store()
    templates: list[dict] = []
    seen: set[str] = set()
    for item in raw_templates:
        if not isinstance(item, dict):
            continue
        name = clean_template_name(item.get("name"))
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            log.warning("templates: duplicate name %r ignored", name)
            continue
        seen.add(key)
        entries = normalize_entries(item.get("terms"))
        templates.append({"name": name, "terms": serialize_entries(entries)})
    return {"version": STORE_VERSION, "templates": templates}


def validate_store(store: object) -> list[str]:
    """Return human-readable problems with a store; empty list == valid.

    Unlike ``normalize_store`` (which silently repairs), this flags each
    violation so callers can decide whether to reject the input.
    """
    problems: list[str] = []
    if not isinstance(store, dict):
        return ["store должно быть словарём"]
    if store.get("version") != STORE_VERSION:
        problems.append(f"неизвестная версия хранилища: {store.get('version')!r}")
    templates = store.get("templates")
    if not isinstance(templates, list):
        return ["templates должно быть списком"]
    seen: set[str] = set()
    for index, template in enumerate(templates):
        prefix = f"templates[{index}]"
        if not isinstance(template, dict):
            problems.append(f"{prefix}: должно быть словарём")
            continue
        name = template.get("name")
        if not isinstance(name, str):
            problems.append(f"{prefix}: name должно быть строкой")
        else:
            cleaned = " ".join(name.split())
            if not cleaned:
                problems.append(f"{prefix}: пустое имя")
            elif len(cleaned) > MAX_TEMPLATE_NAME_CHARS:
                problems.append(
                    f"{prefix}: имя длиннее {MAX_TEMPLATE_NAME_CHARS} символов"
                )
            key = cleaned.casefold()
            if key in seen:
                problems.append(f"{prefix}: дубликат имени {cleaned!r}")
            seen.add(key)
        terms = template.get("terms")
        if not isinstance(terms, list):
            problems.append(f"{prefix}: terms должно быть списком")
            continue
        for j, term in enumerate(terms):
            term_prefix = f"{prefix}.terms[{j}]"
            if isinstance(term, str):
                cleaned = " ".join(term.split())
                if not cleaned:
                    problems.append(f"{term_prefix}: пустой термин")
                elif len(cleaned) > MAX_TERM_CHARS:
                    problems.append(
                        f"{term_prefix}: термин длиннее {MAX_TERM_CHARS} символов"
                    )
            elif isinstance(term, dict):
                raw_term = term.get("term")
                if not isinstance(raw_term, str) or not " ".join(raw_term.split()):
                    problems.append(f"{term_prefix}: term должен быть непустой строкой")
                elif len(" ".join(raw_term.split())) > MAX_TERM_CHARS:
                    problems.append(
                        f"{term_prefix}: term длиннее {MAX_TERM_CHARS} символов"
                    )
                variants = term.get("variants")
                if variants is not None:
                    if not isinstance(variants, list):
                        problems.append(f"{term_prefix}: variants должно быть списком")
                    elif len(variants) > MAX_VARIANTS:
                        problems.append(
                            f"{term_prefix}: больше {MAX_VARIANTS} вариантов"
                        )
                    else:
                        for k, variant in enumerate(variants):
                            if not isinstance(variant, str):
                                problems.append(
                                    f"{term_prefix}.variants[{k}]: должно быть строкой"
                                )
            else:
                problems.append(
                    f"{term_prefix}: должен быть строкой или словарём"
                )
    return problems


def find_template(store: dict, name: str) -> dict | None:
    """Return the stored template whose name matches (casefold), or None."""
    key = clean_template_name(name).casefold()
    if not key:
        return None
    for template in store.get("templates") or []:
        if (
            isinstance(template, dict)
            and template.get("name")
            and template["name"].casefold() == key
        ):
            return template
    return None


def upsert_template(store: dict, name: str, terms: object) -> dict:
    """Insert a template or replace the one with the same name (casefold).

    The stored template is normalized and serialized (plain strings collapse);
    the previous position is kept on replace. Raises ``ValueError`` for an
    empty name so the API layer can map it to a user-facing error.
    """
    clean_name = clean_template_name(name)
    if not clean_name:
        raise ValueError("template name must not be empty")
    entries = normalize_entries(terms)
    template = {"name": clean_name, "terms": serialize_entries(entries)}
    key = clean_name.casefold()
    templates = store.setdefault("templates", [])
    for index, existing in enumerate(templates):
        if (
            isinstance(existing, dict)
            and existing.get("name")
            and existing["name"].casefold() == key
        ):
            templates[index] = template
            return template
    templates.append(template)
    return template


def delete_template(store: dict, name: str) -> bool:
    """Remove a template by name (casefold). Returns whether one was removed."""
    key = clean_template_name(name).casefold()
    if not key:
        return False
    templates = store.get("templates") or []
    for index, existing in enumerate(templates):
        if (
            isinstance(existing, dict)
            and existing.get("name")
            and existing["name"].casefold() == key
        ):
            del templates[index]
            return True
    return False


def merge_local_templates(store: dict, local_store: object) -> tuple[dict, set[str]]:
    """Merge personal (local) templates into the working store, in place.

    Local templates are upserted by casefold-unique name — a local template
    wins over a shared one with the same name — so they show up in snapshots
    and are findable/applicable like any other template. The returned set of
    local names records which backing store owns each visible override; callers
    keep shared and local stores separate when saving, so a gitignored
    ``templates.local.json`` can feed the app without its private terms ever
    reaching the shared file. ``local_store`` is only read.
    """
    names: set[str] = set()
    for template in (local_store or {}).get("templates") or []:
        if not isinstance(template, dict):
            continue
        name = clean_template_name(template.get("name"))
        if not name:
            continue
        names.add(name.casefold())
        upsert_template(store, name, template.get("terms"))
    return store, names


def load_templates(path: Path = TEMPLATES_FILE) -> dict:
    """Load the template store; missing or corrupt file yields an empty store.

    Mirrors ``settings.load``: this never raises, so startup and the API can
    call it unconditionally. Unknown shapes are normalized away.
    """
    if not path.exists():
        return empty_store()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("templates: failed to read %s (%s), using empty store", path, exc)
        return empty_store()
    return normalize_store(raw)


def load_templates_with_fallback(
    path: Path,
    fallback_path: Path,
) -> dict:
    """Load ``path`` or seed an absent writable store from a bundled file.

    An existing writable file always wins, including a deliberately empty or
    corrupt one. This makes starter templates available on a frozen first run
    without re-adding templates that the user later deleted.
    """
    if path.exists():
        return load_templates(path)
    return load_templates(fallback_path)


def save_templates(store: dict, path: Path = TEMPLATES_FILE) -> None:
    """Persist the store atomically and propagate failures to the caller."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(store, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError as exc:
        log.error("templates: failed to save %s: %s", path, exc)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
