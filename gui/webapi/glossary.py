"""Glossary domain of the WebApi bridge: per-meeting glossary, templates,
the apply/undo post pass, and the AI draft flow.

All methods were moved verbatim from ``gui/web_api.py``; the composition root
inherits ``GlossaryMixin`` so the public js_api contract is unchanged.
"""
from __future__ import annotations

import copy
import logging
from pathlib import Path

from templates import (
    MAX_TEMPLATE_NAME_CHARS,
    STORE_VERSION,
    clean_template_name,
    delete_template,
    find_template,
    merge_local_templates,
    upsert_template,
)

from gui.webapi._common import msg


def _exception_msg(exc: Exception) -> dict:
    """Map known provider failures to stable keys, preserving unknown detail."""
    message_key = getattr(exc, "message_key", None)
    if isinstance(message_key, str) and message_key:
        return msg(message_key)
    message = str(exc) or type(exc).__name__
    if "Free model training" in message or "data policy" in message.lower():
        return msg("error.openrouterPrivacyPolicy")
    return msg("error.unexpected", message=message)

log = logging.getLogger(__name__)



def _root():
    """The root bridge module: home of the patchable template-store seams."""
    import gui.web_api as root

    return root


class GlossaryMixin:
    """Glossary content: meeting terms, templates, apply/undo, AI draft."""

    def _glossary_prompt(self) -> str:
        from transcribe.glossary import build_glossary_prompt

        return build_glossary_prompt(
            self.settings.glossary,
            getattr(self, "_meeting_glossary", []),
        )

    def set_glossary(self, value: object) -> dict:
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        # Structured storage: keep {term, variants} entries as-is (collapsed
        # to plain strings when there are no variants); flattening happens
        # only at the prompt boundary, so the panel never degrades the data.
        terms = serialize_entries(normalize_entries(value))
        self.settings.glossary = terms
        if not self._persist_settings():
            return {"ok": False, "error": msg("warn.settingsSaveFailed")}
        self._put("settings", {"glossary": list(terms)})
        return {"ok": True, "glossary": list(terms)}

    # --------------------------------------------------- glossary templates
    def _templates_snapshot(self) -> list:
        """Deep-copied template list for events and initial state."""
        store = getattr(self, "_templates", None)
        if store is None:
            return []
        lock = getattr(self, "_templates_lock", None)
        if lock is None:
            return copy.deepcopy(store.get("templates", []))
        with lock:
            return copy.deepcopy(store.get("templates", []))

    def _ensure_template_backing_stores(self) -> None:
        """Recover separate shared/local stores for lightweight test objects.

        Production instances initialize both stores before the effective
        overlay. Tests that construct ``WebApi`` with ``__new__`` historically
        set only ``_templates``; deriving the backing stores keeps those tests
        and defensive partial instances compatible.
        """
        if hasattr(self, "_shared_templates") and hasattr(self, "_local_templates"):
            return
        effective = getattr(self, "_templates", {"version": STORE_VERSION, "templates": []})
        local_names = set(getattr(self, "_local_template_names", set()))
        templates = effective.get("templates", []) if isinstance(effective, dict) else []
        self._shared_templates = {
            "version": effective.get("version", STORE_VERSION),
            "templates": copy.deepcopy([
                template
                for template in templates
                if not (
                    isinstance(template, dict)
                    and template.get("name")
                    and template["name"].casefold() in local_names
                )
            ]),
        }
        self._local_templates = {
            "version": STORE_VERSION,
            "templates": copy.deepcopy([
                template
                for template in templates
                if (
                    isinstance(template, dict)
                    and template.get("name")
                    and template["name"].casefold() in local_names
                )
            ]),
        }

    def _rebuild_template_overlay(self) -> None:
        """Recreate the visible store with local templates over shared ones."""
        self._ensure_template_backing_stores()
        effective = copy.deepcopy(self._shared_templates)
        self._templates, self._local_template_names = merge_local_templates(
            effective,
            self._local_templates,
        )

    def _save_template_store(self) -> bool:
        """Persist the shared template store; local-only templates never reach disk.

        The shared and local stores remain separate in memory, so a local
        template that shadows the same shared name cannot delete that shared
        entry and can never leak into ``templates.json``. Callers hold
        ``_templates_lock``, so disk writes cannot interleave.
        """
        self._ensure_template_backing_stores()
        try:
            _root().save_templates(self._shared_templates)
        except Exception:  # noqa: BLE001
            log.exception("template store save failed")
            self._put("warn", msg("error.templateSaveFailed"))
            return False
        return True

    def _save_local_template_store(self) -> bool:
        """Persist personal templates only to the gitignored local store."""
        self._ensure_template_backing_stores()
        try:
            _root().save_templates(self._local_templates, _root().LOCAL_TEMPLATES_FILE)
        except Exception:  # noqa: BLE001
            log.exception("local template store save failed")
            self._put("warn", msg("error.templateSaveFailed"))
            return False
        return True

    def list_glossary_templates(self) -> dict:
        """Return all stored templates for the manager UI."""
        return {"ok": True, "templates": self._templates_snapshot()}

    def save_glossary_template(self, name: object, terms: object) -> dict:
        """Create or replace a template by name (casefold-unique).

        Terms are normalized and serialized (plain strings collapse); an
        existing template with the same name keeps its position. Emits a
        ``glossary_templates`` event so the manager and the Recorder picker
        stay in sync.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        raw_name = str(name or "").strip()
        if not raw_name:
            return {"ok": False, "error": msg("error.templateNameEmpty")}
        if len(" ".join(raw_name.split())) > MAX_TEMPLATE_NAME_CHARS:
            return {"ok": False, "error": msg("error.templateNameTooLong")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            local = find_template(self._local_templates, raw_name) is not None
            target_store = self._local_templates if local else self._shared_templates
            try:
                template = upsert_template(target_store, raw_name, terms)
            except ValueError:
                return {"ok": False, "error": msg("error.templateNameEmpty")}
            self._rebuild_template_overlay()
            saved = (
                self._save_local_template_store()
                if local
                else self._save_template_store()
            )
            if not saved:
                return {"ok": False, "error": msg("error.templateSaveFailed")}
        self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "template": template}

    def rename_glossary_template(self, old_name: object, new_name: object) -> dict:
        """Rename a template, rejecting collisions with an existing name.

        Renaming to a case-variant of the same name ("Acme" → "acme") is
        allowed and replaces the name in place.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        raw_new = str(new_name or "").strip()
        if not raw_new:
            return {"ok": False, "error": msg("error.templateNameEmpty")}
        if len(" ".join(raw_new.split())) > MAX_TEMPLATE_NAME_CHARS:
            return {"ok": False, "error": msg("error.templateNameTooLong")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            template = find_template(self._templates, str(old_name or ""))
            if template is None:
                return {"ok": False, "error": msg("error.templateNotFound")}
            target = find_template(self._templates, raw_new)
            if target is not None and target is not template:
                return {"ok": False, "error": msg("error.templateNameExists")}
            local = find_template(self._local_templates, str(old_name or "")) is not None
            target_store = self._local_templates if local else self._shared_templates
            backing = find_template(target_store, str(old_name or ""))
            if backing is None:
                return {"ok": False, "error": msg("error.templateNotFound")}
            renamed = dict(backing)
            renamed["name"] = clean_template_name(raw_new)
            index = target_store["templates"].index(backing)
            target_store["templates"][index] = renamed
            self._rebuild_template_overlay()
            saved = (
                self._save_local_template_store()
                if local
                else self._save_template_store()
            )
            if not saved:
                return {"ok": False, "error": msg("error.templateSaveFailed")}
        self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "template": renamed}

    def delete_glossary_template(self, name: object) -> dict:
        """Delete a template by name; idempotent.

        Applied templates are copies in the per-meeting glossary, so deleting
        the template never breaks a meeting. Emits ``glossary_templates``.
        """
        if self._reject_locked_configuration():
            return {"ok": False, "error": msg("warn.settingsLocked")}
        with self._templates_lock:
            self._ensure_template_backing_stores()
            local = find_template(self._local_templates, str(name or "")) is not None
            target_store = self._local_templates if local else self._shared_templates
            removed = delete_template(target_store, str(name or ""))
            if removed:
                self._rebuild_template_overlay()
            saved = True
            if removed:
                saved = (
                    self._save_local_template_store()
                    if local
                    else self._save_template_store()
                )
            if removed and not saved:
                return {"ok": False, "error": msg("error.templateSaveFailed")}
        if removed:
            self._put("glossary_templates", {"templates": self._templates_snapshot()})
        return {"ok": True, "deleted": removed}

    def apply_glossary_template(self, name: object) -> dict:
        """Seed the per-meeting glossary from a stored template (apply before).

        Copies the template's terms (canonical + variants, collapsed to plain
        strings when an entry has no variants) into the ephemeral meeting
        glossary (the Recorder chips), so recording, import, batch, and live
        all pick them up through ``_glossary_prompt()`` with no pipeline
        change and the variants stay editable in the panel. Also records the
        applied template as ``_meeting_template`` provenance (name + entries)
        for the post-transcription pass. Accepted while recording, like
        ``set_meeting_glossary``; applied terms are copies, so deleting the
        template later never breaks a meeting.
        """
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        template = find_template(self._templates, str(name or ""))
        if template is None:
            return {"ok": False, "error": msg("error.templateNotFound")}
        terms = serialize_entries(normalize_entries(template.get("terms")))
        self._meeting_glossary = terms
        self._meeting_template = {
            "name": template["name"],
            "entries": list(template.get("terms", [])),
        }
        return {
            "ok": True,
            "meeting_glossary": list(terms),
            "template": dict(self._meeting_template),
        }

    def apply_template_to_transcript(
        self, name: object, preview_only: bool = False
    ) -> dict:
        """Apply a glossary template's post pass to the current workspace.

        Deterministic rewrite (design §6): every occurrence of a term's
        variants (and of the canonical spelling itself) is replaced with the
        canonical form — case-insensitive, whole-word, offline, engine-free.

        With ``preview_only=True`` nothing is mutated: per-segment changes
        (index, old, new, replacement count) are returned for the UI to show
        before committing. Otherwise copied workspace segments replace the
        current display/raw snapshots and a ``done`` event is emitted, which marks the transcript
        unsaved (the user re-saves explicitly — post-apply never auto-saves)
        and refreshes the transcript view.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": msg("error.batchRunning")}
        if getattr(self, "_analyzing", False) or getattr(
            self, "_asking_question", False
        ):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        store = getattr(self, "_templates", None)
        template = find_template(store, str(name or "")) if store is not None else None
        if template is None:
            return {"ok": False, "error": msg("error.templateNotFound")}
        segments = copy.deepcopy(list(getattr(self, "_last_segments", []) or []))
        if not segments:
            return {"ok": False, "error": msg("error.noDataToSave")}
        from transcribe.glossary import apply_entries

        if preview_only:
            changes: list[dict] = []
            applied = 0
            for index, segment in enumerate(segments):
                old = (
                    segment.get("text")
                    if isinstance(segment, dict)
                    else getattr(segment, "text", "")
                )
                clone = copy.deepcopy([segment])
                _, seg_stats = apply_entries(clone, template.get("terms"))
                new = (
                    clone[0].get("text")
                    if isinstance(clone[0], dict)
                    else getattr(clone[0], "text", "")
                )
                count = sum(seg_stats.values())
                if new != old:
                    changes.append(
                        {"index": index, "old": old, "new": new, "count": count}
                    )
                    applied += count
            return {"ok": True, "applied": applied, "changes": changes, "preview": True}

        # Keep the pre-apply snapshot for the one-level undo; a re-apply
        # replaces the buffer so undo always restores the state before the
        # most recent application.
        undo = {
            "segments": copy.deepcopy(getattr(self, "_last_segments", []) or []),
            "raw_segments": copy.deepcopy(
                getattr(self, "_last_segments_raw", []) or []
            ),
            "analysis": copy.deepcopy(getattr(self, "_last_analysis", None)),
            "analysis_state": getattr(self, "_analysis_state", "idle"),
            "analysis_error": copy.deepcopy(getattr(self, "_analysis_error", "")),
            "content_dirty": bool(
                getattr(self, "_transcript_content_dirty", False)
            ),
            "saved_after_apply": False,
        }
        segments, stats = apply_entries(segments, template.get("terms"))
        if not stats:
            self._template_apply_undo = None
            return {"ok": True, "applied": 0, "changes": [], "preview": False}
        raw_segments = copy.deepcopy(undo["raw_segments"])
        if raw_segments:
            apply_entries(raw_segments, template.get("terms"))
        with self._transcribe_state_lock:
            self._template_apply_undo = undo
            self._last_segments = segments
            if raw_segments:
                self._last_segments_raw = raw_segments
            self._content_gen += 1
            self._transcript_content_dirty = True
        self._clear_analysis()
        self._clear_questions()
        self._put(
            "done",
            (
                self._last_stem,
                self._segment_payload(segments),
                self._last_mode,
                {"draft": False, "finalizing": False},
            ),
        )
        return {
            "ok": True,
            "applied": sum(stats.values()),
            "stats": stats,
            "changes": [],
            "preview": False,
        }

    def undo_template_apply(self) -> dict:
        """Revert the most recent ``apply_template_to_transcript`` (one level).

        Restores the pre-apply segment snapshot and emits a ``done`` event so
        the workspace and the save flow reflect the original text again. The
        buffer is cleared on any fresh transcription or loaded meeting, so a
        stale call returns ``undone: False`` instead of corrupting newer
        content.
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": msg("error.stopRecordingFirst")}
        if (
            getattr(self, "_transcribing", False)
            or getattr(self, "_saving_recording", False)
            or getattr(self, "_batch_running", False)
            or getattr(self, "_analyzing", False)
            or getattr(self, "_asking_question", False)
        ):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        snapshot = getattr(self, "_template_apply_undo", None)
        if not snapshot:
            return {"ok": True, "undone": False}
        restored = copy.deepcopy(snapshot["segments"])
        with self._transcribe_state_lock:
            self._last_segments = restored
            self._last_segments_raw = copy.deepcopy(snapshot["raw_segments"])
            self._template_apply_undo = None
            self._content_gen += 1
            self._transcript_content_dirty = bool(
                snapshot["content_dirty"] or snapshot["saved_after_apply"]
            )
            self._last_analysis = copy.deepcopy(snapshot["analysis"])
            self._analysis_state = snapshot["analysis_state"]
            self._analysis_error = copy.deepcopy(snapshot["analysis_error"])
        self._put("analysis_done", self._last_analysis)
        self._put("analysis_state", self._analysis_state)
        self._put("analysis_error", self._analysis_error)
        self._clear_questions()
        self._put(
            "done",
            (
                self._last_stem,
                self._segment_payload(restored),
                self._last_mode,
                {"draft": False, "finalizing": False},
            ),
        )
        return {"ok": True, "undone": True}

    def re_transcribe_with_template(self, name: object) -> dict:
        """Re-transcribe the current/loaded meeting with a glossary template.

        Reuses the normal transcription pipeline on the existing source audio
        (the ``recordings/`` copies that ``load_meeting`` restores into
        ``_last_wavs``, or the current workspace's tracks): the template's
        terms seed the per-meeting glossary before the pass starts, and the
        meeting's own mode / diarization / speaker limit are restored, so a
        saved Call, Room, or Online meeting comes back the way it was.

        The engine/model come from the current settings (the same behavior as
        ``transcribe_last``). When the source audio is gone the API refuses
        with ``error.retranscribeNoAudio`` and the UI should fall back to the
        deterministic post pass (``apply_template_to_transcript``).
        """
        if getattr(self, "session", None) is not None:
            return {"ok": False, "error": msg("error.stopRecordingFirst")}
        if getattr(self, "_transcribing", False):
            return {"ok": False, "error": msg("error.waitTranscription")}
        if getattr(self, "_saving_recording", False):
            return {"ok": False, "error": msg("error.waitSavePrevious")}
        if getattr(self, "_batch_running", False):
            return {"ok": False, "error": msg("error.batchRunning")}
        if getattr(self, "_analyzing", False) or getattr(
            self, "_asking_question", False
        ):
            return {"ok": False, "error": msg("error.waitCurrentOp")}
        store = getattr(self, "_templates", None)
        template = find_template(store, str(name or "")) if store is not None else None
        if template is None:
            return {"ok": False, "error": msg("error.templateNotFound")}
        existing = {
            key: value
            for key, value in (getattr(self, "_last_wavs", {}) or {}).items()
            if value and Path(value).exists()
        }
        if not existing:
            return {"ok": False, "error": msg("error.retranscribeNoAudio")}
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        self._meeting_glossary = serialize_entries(
            normalize_entries(template.get("terms"))
        )
        self._meeting_template = {
            "name": template["name"],
            "entries": list(template.get("terms", [])),
        }
        started = self._start_transcription(
            existing,
            self._last_stem or Path(next(iter(existing.values()))).stem,
            mode_key=self._last_mode,
            with_diarization=getattr(self, "_last_with_diarization", True),
            max_speakers=getattr(self, "_last_max_speakers", None),
            invalidate_saved_analysis=True,
        )
        if not started:
            return {"ok": False, "error": msg("error.transcriptionStartFailed")}
        return {"ok": True}

    def set_meeting_glossary(self, value: object) -> dict:
        from templates import serialize_entries
        from transcribe.glossary import normalize_entries

        terms = serialize_entries(normalize_entries(value))
        self._meeting_glossary = terms
        return {"ok": True, "meeting_glossary": list(terms)}

    def _glossary_draft_readiness(self) -> tuple[str, bool]:
        """Which analysis provider can draft a template right now.

        OpenRouter is ready when its key is saved (the model has a default);
        Custom API is ready when a model is selected on a valid base URL —
        the key stays optional because localhost servers rarely need one;
        Groq is ready when the shared transcription key is saved (the model
        has a default).
        """
        provider = self.settings.analysis_provider
        if provider == "custom":
            base_url = str(self.settings.custom_api_base_url or "").strip()
            model = str(self.settings.custom_api_model or "").strip()
            return ("custom", bool(base_url and model))
        if provider == "groq":
            return ("groq", bool(getattr(self, "_groq_key", "")))
        return ("openrouter", bool(getattr(self, "_openrouter_key", "")))

    def get_glossary_draft_state(self) -> dict:
        """Readiness for the hub's AI "Generate" button (no caching)."""
        provider, ready = self._glossary_draft_readiness()
        return {"ok": True, "ready": ready, "provider": provider}

    def get_glossary_draft_prompt(self, description: object, target: object = None) -> dict:
        """The paste-ready prompt text for the manual external-AI draft flow.

        Purely local text assembly — no provider readiness required and
        nothing leaves the machine until the user pastes it somewhere.
        """
        from analysis.glossary_draft import (
            DraftDescriptionError,
            build_glossary_draft_prompt,
        )

        try:
            prompt = build_glossary_draft_prompt(
                description,
                target=target,
                output_language=self.settings.ui_language or None,
            )
        except DraftDescriptionError:
            return {"ok": False, "error": msg("error.draftDescriptionRequired")}
        return {"ok": True, "prompt": prompt}

    def import_glossary_draft(self, text: object) -> dict:
        """Parse a manually pasted external-AI answer into draft entries.

        Local parsing only. On failure the payload carries ``detail`` — the
        raw parse error text the UI offers to copy back into the external AI
        together with its JSON, so the AI can fix its own answer.
        """
        from analysis.core import AnalysisError
        from analysis.glossary_draft import parse_glossary_draft_text

        try:
            entries = parse_glossary_draft_text(text)
        except AnalysisError as exc:
            return {
                "ok": False,
                "error": msg("error.draftImportFailed"),
                "detail": str(exc),
            }
        return {"ok": True, "entries": entries}

    def generate_glossary_draft(self, description: object, target: object = None, existing: object = None) -> dict:
        """Draft glossary entries from a role/topic description.

        Calls the configured analysis provider with the description only —
        never a transcript, meeting, or glossary content — and returns the
        normalized entry list. ``target`` is the requested entry count (the
        core clamps it to 10..250; junk falls back to 100). Nothing is saved:
        the draft lands in the frontend editor and persists only through the
        existing manual save.
        """
        from analysis.core import AnalysisError
        from analysis.glossary_draft import (
            DraftDescriptionError,
            DraftProviderError,
            clean_description,
            generate_glossary_draft as _generate,
        )

        provider, ready = self._glossary_draft_readiness()
        if not ready:
            return {"ok": False, "error": msg("error.draftProviderNotReady")}
        if not clean_description(description):
            return {"ok": False, "error": msg("error.draftDescriptionRequired")}
        model = (
            self.settings.openrouter_model
            if provider == "openrouter"
            else (
                self.settings.groq_analysis_model
                if provider == "groq"
                else self.settings.custom_api_model
            )
        )
        try:
            if provider == "openrouter":
                from analysis import openrouter as transport_module

                request_json = transport_module._request_json
                # Inside the guarded block: a catalogue hiccup (or any
                # unexpected failure in the capability lookup) must surface
                # as a localized payload, not a rejected JS promise.
                structured = self._openrouter_supports_structured_output(model)
            elif provider == "groq":
                from analysis import groq as transport_module

                request_json = transport_module._request_json
                structured = True
            else:
                from analysis import custom_api as transport_module

                def request_json(
                    payload, api_key, _base=self.settings.custom_api_base_url
                ):
                    return transport_module._request_json(
                        payload, api_key, base_url=_base
                    )

                structured = True
            entries = _generate(
                description,
                provider=provider,
                transport=request_json,
                model=model,
                api_key=(
                    self._openrouter_key
                    if provider == "openrouter"
                    else (
                        self._groq_key
                        if provider == "groq"
                        else self._custom_api_key
                    )
                ),
                base_url=self.settings.custom_api_base_url or "",
                output_language=self.settings.ui_language or None,
                structured_output=structured,
                target=target,
                existing=existing,
                # Drafting a term list is a divergent task; hybrid-reasoning
                # models skip their hidden-reasoning pass so generation does
                # not stall for minutes before the JSON appears.
                disable_reasoning=(provider == "openrouter"),
                disable_thinking=(provider == "custom"),
                disable_reasoning_effort=(provider == "groq"),
                # The same privacy contract as summary/Q&A: the user's
                # data-collection choice travels with every OpenRouter
                # request ("deny" unless explicitly allowed).
                provider_options=(
                    {
                        "data_collection": (
                            "allow"
                            if self.settings.openrouter_allow_data_collection
                            else "deny"
                        )
                    }
                    if provider == "openrouter"
                    else None
                ),
            )
        except (DraftDescriptionError, DraftProviderError) as exc:
            return {"ok": False, "error": _exception_msg(exc)}
        except AnalysisError as exc:
            return {"ok": False, "error": _exception_msg(exc)}
        except Exception as exc:  # noqa: BLE001
            # A raw transport failure (dropped connection, timeout) must
            # still surface as a localized payload, not a rejected promise.
            return {"ok": False, "error": _exception_msg(exc)}
        return {"ok": True, "entries": entries}

