"""Transcription parameters: anti-hallucination + language (plan items 4, 5).

Hallucination in Whisper is well-documented: on silence or noise it tends to
emit stray phrases ("Thank you.", "Subscribe!"). We centralize the knobs
that suppress this and apply them consistently across both engines.

Language: never hardcode "ru" — the GUI lets the user pick auto/ru/en. On
mixed ru/en speech, forcing one language degrades the other; auto-detect is
the safer default but can still mis-detect short clips, so the override
exists (item 5).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class TranscribeParams:
    """Parameters shared by WhisperX and Groq backends.

    Names mirror faster-whisper's TranscribeOptions where applicable so the
    same dict can be passed through with minimal translation.
    """

    language: Optional[str]        # None == auto-detect; or "ru"/"en"
    vad_filter: bool = True        # item 4 — strip non-speech before decoding
    # Anti-hallucination thresholds (item 4). These are faster-whisper names;
    # Groq ignores no_speech_threshold / log_prob_threshold (server-side VAD).
    no_speech_threshold: float = 0.6      # drop segments where speech prob < this
    compression_ratio_threshold: float = 2.4  # drop overly-repetitive segments
    log_prob_threshold: float = -1.0       # drop segments with avg logprob below this
    # Temperature fallback: try greedy (0) first, then climb on failure.
    temperatures: tuple[float, ...] = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
    beam_size: int = 5
    # Conditioning: suppress Whisper's built-in hallucination trigger tokens.
    condition_on_previous_text: bool = False
    # Optional glossary prompt (names/terms to recognise exactly). Empty means
    # the engines receive no prompt at all, preserving language auto-detect.
    initial_prompt: str = ""

    def language_for(self, engine: str) -> Optional[str]:
        """Normalize the language value for a given backend.

        - Groq accepts None (auto) or a 2-letter code; same as our internal.
        - faster-whisper accepts None or a code; same.
        We keep the value verbatim but expose this hook so future divergence
        (e.g. an engine wanting full codes) lives in one place.
        """
        code = (self.language or "").strip().lower() or None
        if code == "auto":
            return None
        return code


def default_params(language: str = "auto", initial_prompt: str = "") -> TranscribeParams:
    """Build params from the GUI's language string ('auto' | 'ru' | 'en')."""
    lang = None if language == "auto" else language
    return TranscribeParams(language=lang, initial_prompt=initial_prompt or "")
