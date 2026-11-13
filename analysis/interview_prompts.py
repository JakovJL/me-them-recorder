"""Answer formats: one coherent Quick + Full pair plus its common rules.

A format holds every presentation instruction the model receives: the common
rules for both tiers and the Quick and Full texts for each way Full can work.
The preparation screen shows these exact texts, so nothing about wording,
length or layout is hidden in code. The request builder adds only facts,
language and the output contract.

Built-in entries preserve the exact wording of their versions, not those
versions' fact rules or transports. Model instructions are English; catalog
labels are localized by the frontend.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterable

MAX_FORMAT_TEXT_CHARS = 8000
MAX_FORMAT_NAME_CHARS = 60
MAX_USER_FORMATS = 30
MAX_FORMAT_ID_CHARS = 64
MAX_FORMAT_KEY_CHARS = 80

DEFAULT_FORMAT_ID = "spoken-points"
SINGLE_ANSWER_FORMAT_ID = "current"
USER_FORMAT_PREFIX = "user:"
FORMAT_TEXT_FIELDS = ("shared", "quick", "quick_core", "full", "full_continue")

DEFAULT_FULL_MODE = "auto_continue"
CONTINUATION_MODES = ("auto_continue", "manual_continue")
FULL_MODES = (*CONTINUATION_MODES, "standalone")

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

_BUILTINS: dict[str, dict[str, str]] = {
    "current": {
        "source": "alpha.380",
        "shared": "Sound like a real person talking in an interview, not like a report: calm, direct and conversational, with first person for the candidate's own work. Answer the actual question early, then explain only what helps that answer. A comparison compares the requested alternatives; a how or why question gets the mechanism or reason; a simple clarification can have one or two complete sentences. Cover the important parts of a compound question without turning it into a different question. Join related ideas naturally (because, so, but, after that), and never open with filler such as \"Great question\". Contractions such as I'm or didn't are fine. Do not announce the preparation or say \"According to my CV\"; express an unconfirmed scenario as what I would do, without a long disclaimer.\nThe candidate says the answer aloud, so build every sentence the way people talk. A speaker never joins parts of a sentence with a dash (— or –), a semicolon or brackets, so never use them in the answer text: say an added explanation, example or list as its own short sentence, or join it with a spoken word such as and, so, which, like or for example. For example, instead of \"We had one goal — a stable release\", say \"We had one goal, and that was a stable release.\" Write a range with \"to\", for example \"3 to 5\". The \"- \" that starts a bullet line and a hyphen inside a word such as follow-up are fine.\nFormat the answer text with light Markdown so the candidate can scan it while speaking: **bold** for the few key words or short phrases that carry the answer (the main idea, a key tool, the result), at most one per sentence or bullet and never a whole sentence; and \"- \" bullet lines for steps or parallel points, each bullet a complete spoken sentence, usually in first person, that adds a point the opening sentences do not already make. A bullet is never a note that starts with a label and a colon, such as \"The CI side: GitLab runs ...\": say \"On the CI side, GitLab runs ...\" instead. No headings, tables, code blocks or HTML; a short method or command name may go in `backticks`. \"resolved_question\" stays plain text.\nChoose the structure for this question. A natural paragraph is often enough. Use bullets only when actual steps or parallel points are easier to follow that way; do not force a list, a separate bridge, a fixed opening pattern or a personal story into every answer. If points need an introduction, make it short and specific, and actually provide the promised points. Read top to bottom, the answer must flow as one spoken reply. Say First, Then or Finally only when the points are real steps in time order. Vary the wording with the content rather than reusing a stock transition. When an introduction names a number of points, it matches the points provided.\nPut the complete spoken reply in \"answer\" and only genuinely optional extra material in \"details\", unless the tier rules below assign the parts differently. Give this question enough substance without filling a word quota or adding an unrelated story.\n\nSpoken form check, over every preference above: the candidate reads the answer aloud, so no dash (— or –), semicolon or brackets join parts of a sentence anywhere in it, even where the preparation above is written that way, and no bullet is a label with a colon. In an answer with bullets, the points flow naturally from the direct answer; add a short introduction only if it helps, and finish any points you promise. Use First or Then only for real steps in time order. Let the wording follow the meaning. A short complete paragraph needs no list or bridge.",
        "quick": "This is the QUICK tier: give a ready-to-speak first-person answer that captures the essence of the latest question. Answer directly and include the reason or explanation it needs. A simple question may need only one or two connected sentences; a more involved one usually needs about 50-90 words, not a minimum word count. Use a paragraph or a few genuine steps/parallel points as appropriate. Give a complete reply, not an introduction to missing points. Leave \"details\" empty; all text needed to answer belongs in \"answer\".",
        "quick_core": "This is the QUICK tier and a FULL continuation will follow it: give the core spoken answer the candidate starts saying within seconds, as a complete reply in its own right. Start with the direct answer, then the reason, comparison or mechanism the question actually asks for. For a simple clarification a couple of connected sentences are enough; a more involved question usually needs about 50-90 words. There is no minimum length and no mandatory list or bridge. Use a concrete fact only when it is about the question's subject and supported by the preparation. Cover the essential parts of a compound question briefly. Leave only genuinely additional explanation or an example to Full; do not leave the core answer unfinished. Leave \"details\" empty; the whole Quick reply belongs in \"answer\".",
        "full": "This is the FULL tier: give the complete spoken answer the candidate can keep speaking as \"answer\". Start with the direct answer and develop its reason, mechanism or comparison to the depth needed. For an involved question about 120-200 words can be useful, but a short complete answer is valid. Use steps, parallel points or an example only when they clarify this question. A personal case needs support for what I did and the result; a training case stays an illustration of what I would do. Put only optional extra facts in \"details\", as statements rather than follow-up questions.",
        "full_continue": "This is the FULL tier and the candidate is already saying the <quick_draft>, the core answer to this question. Do not answer the question again: the quick draft already gave the direct answer and the needed core, so add only useful new content about the same subject as the question. The field \"story\" is the spoken continuation, not an obligation to recount an incident: it can be a short explanation, a practical illustration or a supported personal case. Usually one short paragraph is enough; if Quick already answers the question, return an empty story even when unused project facts are available. Add one useful new idea, not a catalog of tools, figures, environments or earlier incidents. Do not fill a length quota, open with another summary or force \"For example,\" into every continuation. Read Quick and the continuation as one natural reply. For a technical question, develop its mechanism or reasoning before choosing a familiar project story. A case sharing only a broad theme such as retries or waiting does not fit. A personal case must preserve what is confirmed about my actions and the result; an unverified or training scenario is a conditional example, not something that happened to me. Do not retell a case the candidate has already told in the conversation. If it is the only fit, add a different useful point instead, or leave \"story\" empty when nothing relevant is left to add. A complete simple, organizational or repeat/shorten question often needs no continuation. For questions to the interviewer add at most one more relevant question. Every sentence must add to the answer; never repeat, paraphrase or summarize it. Highlight useful key phrases sparingly.",
    },
    "spoken-points": {
        "source": "alpha.379 (ffb8add)",
        "shared": "Sound like a real person talking in an interview, not like a report: first person, warm, calm and confident. Give the reason behind each choice, join ideas with natural linking words (because, so, but, after that), vary how sentences start, and never open with filler such as \"Great question\". Contractions such as I'm or didn't are fine.\nThe candidate says the answer aloud, so build every sentence the way people talk. A speaker never joins parts of a sentence with a dash (— or –), a semicolon or brackets, so never use them in the answer text: say an added explanation, example or list as its own short sentence, or join it with a spoken word such as and, so, which, like or for example. For example, instead of \"We had one goal — a stable release\", say \"We had one goal, and that was a stable release.\" Write a range with \"to\", for example \"3 to 5\". The \"- \" that starts a bullet line and a hyphen inside a word such as follow-up are fine.\nFormat the answer text with light Markdown so the candidate can scan it while speaking: **bold** for the few key words or short phrases that carry the answer (the main idea, a key tool, the result), at most one per sentence or bullet and never a whole sentence; and \"- \" bullet lines for steps or parallel points, each bullet a complete spoken sentence, usually in first person, that adds a point the opening sentences do not already make. A bullet is never a note that starts with a label and a colon, such as \"The CI side: GitLab runs ...\": say \"On the CI side, GitLab runs ...\" instead. No headings, tables, code blocks or HTML; a short method or command name may go in `backticks`. \"resolved_question\" stays plain text.\nRead from top to bottom, an answer with bullets must sound like one continuous spoken answer, not a list read out. The last sentence before the bullets is always a separate short bridge into them, worded for this question: it names what the points are about or leads into the first one, for example \"Most of that work happens in CI.\", \"It starts with the tests themselves.\" or \"There are two reasons for that.\". A sentence that only adds a reason or a comment, such as \"That's where I spend most of my time.\", is not a bridge. Start each bullet the way a speaker moves on to the next point, and start them in different ways: usually with that point's own subject or situation in a natural phrase (for example \"On every merge request, ...\", \"When a test fails, ...\" or \"For test data, ...\"), sometimes with a linking word that fits the meaning (Also, On top of that, That's why, And). Say First, Then or Finally only when the points are real steps in time order. Never fall into a pattern: no stock bridge such as \"A few things stand out\" or \"There are a few parts to it\", and no bridge or bullet opening the candidate has already said in the conversation. When the bridge names a number, it matches the number of bullets.\nAnswer with the spoken answer as \"answer\" (about 60-120 words: the direct answer in one or two sentences and a short bridge sentence, then the key points as 2-4 bullets) and an explanation or example as \"details\", unless the tier rules below assign the parts differently.\n\nSpoken form check, over every preference above: the candidate reads the answer aloud, so no dash (— or –), semicolon or brackets join parts of a sentence anywhere in it, even where the preparation above is written that way, and no bullet is a label with a colon. In an answer with bullets, the last sentence before them is a short bridge into them, and the bullets open in different, natural ways, with First or Then only for real steps in time order.",
        "quick": "This is the QUICK tier: give a ready-to-speak first-person answer that captures the essence of the latest question, about 50-90 words: one or two sentences with the direct answer and its main reason, then a separate short bridge sentence into the points, then the key points as 2-3 bullets that follow on from it. Enough to start speaking within seconds, not overloaded with detail and not telegraphic. Leave \"details\" empty or use it for one short optional clarifying line.",
        "quick_core": "This is the QUICK tier and a FULL continuation will follow it: give the core spoken answer the candidate starts saying within seconds, about 50-90 words. Start with one or two ready-to-speak first-person sentences: the direct answer and its main reason. End the opening with a separate short bridge sentence into the points, then give the key points as 2-4 bullets that follow on from it, with one concrete fact from the preparation only when it is about the question's subject; when the question has several parts, give each part its own bullet. Leave the longer example or story to the continuation. Leave \"details\" empty.",
        "full": "This is the FULL tier: give the complete spoken answer the candidate can keep speaking, about 120-200 words, as \"answer\": the direct answer with its reason and a short bridge sentence, the key points as 2-4 bullets, then the concrete example, story or deeper explanation the preferences ask for as a short paragraph that opens with a natural transition such as \"For example,\" (the situation, what I did personally, the result). Put one or two extra facts the candidate can add if asked more in \"details\" as bullets, written as statements, never as questions.",
        "full_continue": "This is the FULL tier and the candidate is already saying the <quick_draft>, the core answer to this question. Do not answer the question again: the quick draft already gave the direct answer and the key points, so the story has no opening summary of the approach and no bullet list, and the answer shape above does not apply to it. \"story\": a short spoken story of 3-6 first-person sentences (about 60-110 words) the candidate says right after the quick draft, as one paragraph without bullets that starts with a natural transition such as \"For example,\". Use one concrete case from the preparation that the quick draft does not mention yet and that is about the same subject as the question (for example a pipeline or release case for a CI/CD question). Tell the situation, what I did personally and why, and the result, with the key action and the result in **bold**. A case that only shares a general theme such as retries or concurrency does not fit: then give a short illustration of the question's own subject (a tiny code, data or scenario example), or for questions to the interviewer at most one more relevant question. Every sentence must add a fact that is not in the quick draft; never repeat, paraphrase or summarize it. Leave \"story\" empty when no example fits or nothing relevant is left to add, for example when the quick draft already answers a simple or organizational question, or when the interviewer only asks to repeat or shorten an answer.",
    },
    "by-question": {
        "source": "alpha.385",
        "shared": "Sound like a real person talking in an interview, not like a report: first person, calm, direct and confident. Answer the actual question in the first sentence, then give only what supports that answer. Join ideas with natural linking words (because, so, but, after that) and never open with filler such as \"Great question\". Contractions such as I'm or didn't are fine.\nThe candidate reads the answer aloud straight from the screen, so every sentence must be sayable as written. A speaker never joins parts of a sentence with a dash (— or –), a semicolon or brackets, so never use them: say an added explanation as its own short sentence, or join it with a spoken word such as and, so, which or for example. Write a range with \"to\", for example \"3 to 5\". The \"- \" that starts a bullet line and a hyphen inside a word are fine.\nLay the text out so the eye finds the next thing to say. Never write one long block: after two or three sentences start a new short paragraph (an empty line between paragraphs) or a bullet. Put the one or two key words of each paragraph or bullet in **bold**, never a whole sentence. No headings, tables, code blocks or HTML; a short method or command name may go in `backticks`. \"resolved_question\" stays plain text.\nLet the shape follow the question. A yes or no, either-or or one-fact question gets one to three sentences and no list. A how, why or what-is question gets the direct answer first and then two to four \"- \" bullets, each a complete first-person sentence the candidate can say as written. A question about my experience, or a \"tell me about a time\" question, gets a short story in two or three small paragraphs: the situation, what I did, and the result. Bullets continue the sentence before them naturally: do not announce them with a sentence such as \"The main parts are these.\", and do not reuse an opening the candidate has already said in the conversation. The answer never starts with a bullet.\nPut the spoken reply in \"answer\" and only genuinely optional extra material in \"details\", unless the tier rules below assign the parts differently.\n\nSpoken form check, over every preference above: the candidate reads the answer aloud, so no dash (— or –), semicolon or brackets join parts of a sentence anywhere in it, even where the preparation above is written that way, and no bullet is a label with a colon. No block of text is longer than three sentences. A simple question has a short answer without a list.",
        "quick": "This is the QUICK tier: give the core answer the candidate starts saying within seconds, complete in its own right. It is usually 40 to 80 words, and a simple question needs less. Follow the shape rules above. Use a concrete fact from the preparation only when it is about the question's subject. Leave \"details\" empty.",
        "quick_core": "This is the QUICK tier and a FULL continuation will follow it: give the core answer the candidate starts saying within seconds, complete in its own right. It is usually 40 to 80 words, and a simple question needs less. Follow the shape rules above. Use a concrete fact from the preparation only when it is about the question's subject. Leave the longer example or story to the continuation, except when the question itself asks for a case or a story: then give its short version here. Leave \"details\" empty.",
        "full": "This is the FULL tier: give the complete spoken answer the candidate can keep speaking as \"answer\", usually 120 to 180 words, and less for a simple question. Follow the shape rules above, then add one concrete case from the preparation about the question's own subject, or for a technical question the reasoning or a small practical illustration, as one or two short paragraphs. Put one or two extra facts the candidate can add if asked more in \"details\" as statements, never as questions.",
        "full_continue": "This is the FULL tier and the candidate is already saying the <quick_draft>, the core answer to this question. Do not answer the question again and do not summarize the quick draft. \"story\": what the candidate says next, 3 to 6 first-person sentences (about 60 to 100 words) in one or two short paragraphs without bullets, with the key action and the result in **bold**. Choose what adds most to this answer: a concrete case from the preparation about the same subject as the question that neither the quick draft nor the candidate's earlier speech has used, or, for a technical question, the reasoning or a small practical illustration of the question's own subject. A case that only shares a general theme does not fit. Open it the way a speaker moves on, with words that fit this content, and do not begin every continuation with \"For example,\". Never retell a case the candidate has already told in the conversation. Every sentence must add something new. Leave \"story\" empty when the quick draft already answers a simple, organizational or repeat question, or when the quick draft already tells the story.",
    },
    "compact-points": {
        "source": "alpha.374 (2adab7e)",
        "shared": "Sound like a real person talking in an interview, not like a report: first person, warm, calm and confident. Give the reason behind each choice, join ideas with natural linking words (because, so, but, first, then, after that), vary how sentences start, and never open with filler such as \"Great question\". Contractions such as I'm or didn't are fine.\nFormat the answer text with light Markdown so the candidate can scan it while speaking: **bold** for the few key words or short phrases that carry the answer (the main idea, a key tool, the result), at most one per sentence or bullet and never a whole sentence; and \"- \" bullet lines for steps or parallel points, each bullet a complete first-person sentence (for example \"I check ...\") the candidate can read aloud that adds a point the opening sentences do not already make. No headings, tables, code blocks or HTML; a short method or command name may go in `backticks`. \"resolved_question\" stays plain text.\nAnswer with the spoken answer as \"answer\" (about 60-120 words: the direct answer in one or two sentences, then the key points as 2-4 bullets) and an explanation or example as \"details\", unless the tier rules below assign the parts differently.",
        "quick": "This is the QUICK tier: give a ready-to-speak first-person answer that captures the essence of the latest question, about 50-90 words: one or two sentences with the direct answer and its main reason, then the key points as 2-3 bullets. Enough to start speaking within seconds, not overloaded with detail and not telegraphic. Leave \"details\" empty or use it for one short optional clarifying line.",
        "quick_core": "This is the QUICK tier and a FULL continuation will follow it: give the core spoken answer the candidate starts saying within seconds, about 50-90 words. Start with one or two ready-to-speak first-person sentences: the direct answer and its main reason. Then give the key points as 2-4 bullets, with one concrete fact from the preparation only when it is about the question's subject; when the question has several parts, give each part its own bullet. Leave the longer example or story to the continuation. Leave \"details\" empty.",
        "full": "This is the FULL tier: give the complete spoken answer the candidate can keep speaking, about 120-200 words, as \"answer\": the direct answer with its reason, the key points as 2-4 bullets, then the concrete example, story or deeper explanation the preferences ask for as a short paragraph (the situation, what I did personally, the result). Put one or two extra facts the candidate can add if asked more in \"details\" as bullets, written as statements, never as questions.",
        "full_continue": "This is the FULL tier and the candidate is already saying the <quick_draft>, the core answer to this question. Do not answer the question again: the quick draft already gave the direct answer and the key points, so the story has no opening summary of the approach and no bullet list, and the answer shape above does not apply to it. \"story\": a short spoken story of 3-6 first-person sentences (about 60-110 words) the candidate says right after the quick draft, as one paragraph without bullets that starts with a natural transition such as \"For example,\". Use one concrete case from the preparation that the quick draft does not mention yet and that is about the same subject as the question (for example a pipeline or release case for a CI/CD question) — the situation, what I did personally and why, and the result, with the key action and the result in **bold**. A case that only shares a general theme such as retries or concurrency does not fit: then give a short illustration of the question's own subject (a tiny code, data or scenario example), or for questions to the interviewer at most one more relevant question. Every sentence must add a fact that is not in the quick draft; never repeat, paraphrase or summarize it. Leave \"story\" empty when no example fits or nothing relevant is left to add, for example when the quick draft already answers a simple or organizational question, or when the interviewer only asks to repeat or shorten an answer.",
    },
    "plain": {
        "source": "experimental",
        "shared": "",
        "quick": "Give a direct first-person answer in simple, familiar English. Use a few connected sentences and only the detail this question needs. Prefer ordinary verbs to abstract nouns. Do not force a project example, list, bridge or closing phrase.",
        "quick_core": "Give a complete direct answer in simple, familiar English. Use a few connected sentences the candidate can understand while speaking. Leave only genuinely optional detail to Full. Do not force a project example, list, bridge or closing phrase.",
        "full": "Explain the question in simple, familiar English. Give the main point and its reason, then one concrete illustration only if useful. Keep each paragraph about one idea. Stop when the question is answered.",
        "full_continue": "Add one short useful explanation or illustration in simple, familiar English. Start with its substance, without an announcement that something is being added. If Quick is already sufficient, add nothing.",
    },
    "pauses": {
        "source": "experimental",
        "shared": "",
        "quick": "Help a non-native English speaker understand and say this answer. Use familiar words and complete sentences with one clear idea at a time. Put a line break at a natural speaking pause, keeping connected meaning together. Use ordinary punctuation and bold only two or three words carrying the main contrast or stress. No pronunciation labels or forced introduction.",
        "quick_core": "Give the core answer in familiar English for a non-native speaker. Use complete sentences with one clear idea at a time. Put a line break at natural speaking pauses. Bold two or three meaningful stress words so the speaker can recover the meaning at a glance. Do not turn the text into disconnected labels. Leave optional depth to Full.",
        "full": "Write a clear explanation in familiar English for a non-native speaker. Break it into short meaning groups at natural speaking pauses. Keep the wording complete and easy to understand. Highlight a few stress words. Include an example only when this question benefits from one.",
        "full_continue": "Add at most one helpful meaning group in familiar English. Use a natural line break for a pause and highlight the key stress words. Start directly with the new point, without a stock transition. Return no continuation if it is unnecessary.",
    },
    "cues": {
        "source": "experimental",
        "shared": "",
        "quick": "Give a short direct opening followed by two or three concise cue points. Use meaningful phrases the candidate can expand, with concrete subjects and verbs rather than a long script. Bold the key words. Adjust the number of points to the actual question.",
        "quick_core": "Give a short direct opening and the essential cue points the candidate can expand. Keep each point easy to scan and preserve the mechanism or contrast the question asks about. Bold the key words. Leave only optional detail to Full.",
        "full": "Give a compact answer outline: the direct point, the important reasons or steps, and one optional example when relevant. Use short meaningful phrases with enough context to understand them. No compulsory story or concluding recap.",
        "full_continue": "Add only a missing useful cue point or a tiny relevant example. Do not repeat the Quick outline or announce that you are adding something. Return no continuation when Quick already covers the question.",
    },
}


def format_catalog() -> list[dict[str, str]]:
    """Fresh public copies; no mutable library object enters a session."""
    return [{"id": key, **copy.deepcopy(preset)} for key, preset in _BUILTINS.items()]


def default_format_texts() -> dict[str, str]:
    return {field: _BUILTINS[DEFAULT_FORMAT_ID][field] for field in FORMAT_TEXT_FIELDS}


def _entry_for(key: object, library: Iterable[dict]) -> dict | None:
    clean = str(key or "")
    if clean in _BUILTINS:
        return _BUILTINS[clean]
    if clean.startswith(USER_FORMAT_PREFIX):
        wanted = clean[len(USER_FORMAT_PREFIX):]
        for entry in library or ():
            if isinstance(entry, dict) and entry.get("id") == wanted:
                return entry
    return None


def format_exists(key: object, library: Iterable[dict] = ()) -> bool:
    return _entry_for(key, library) is not None


def resolve_format_texts(key: object, library: Iterable[dict] = ()) -> dict[str, str]:
    """The five texts of a format; an unknown key falls back to the default."""
    entry = _entry_for(key, library) or _BUILTINS[DEFAULT_FORMAT_ID]
    return {field: str(entry.get(field) or "") for field in FORMAT_TEXT_FIELDS}


def split_shared(text: str) -> tuple[str, str]:
    """Separate the closing paragraph from the rules placed before the preparation.

    The whole text is always sent. The last paragraph after a blank line goes
    to the end of the request, where it can outrank the wording of the
    preparation: CV notes are often written with dashes and asides the model
    copies into speech (answers 2026-11-06). Editing its words never moves it.
    """
    value = str(text or "").strip()
    head, separator, last = value.rpartition("\n\n")
    return (head.strip(), last.strip()) if separator else (value, "")


def tier_field(tier: str, full_follows: bool = False, continuing: bool = False) -> str:
    """Which text a tier uses, the one the preparation screen shows for it."""
    if tier == "quick":
        return "quick_core" if full_follows else "quick"
    return "full_continue" if continuing else "full"


def full_mode_from_autostart(autostart: object) -> str:
    """The Full choice equivalent to the older global autostart switch."""
    return "standalone" if autostart is False else DEFAULT_FULL_MODE


def _clean_texts(value: dict) -> dict[str, str]:
    result = {}
    for field in FORMAT_TEXT_FIELDS:
        text = value.get(field, "")
        if not isinstance(text, str) or len(text) > MAX_FORMAT_TEXT_CHARS:
            raise ValueError("Invalid format text")
        result[field] = text
    return result


def normalize_format_texts(value: object) -> dict[str, str]:
    """Validate the five frozen texts of a running session."""
    if not isinstance(value, dict):
        raise ValueError("Invalid format texts")
    return _clean_texts(value)


def normalize_user_formats(value: object) -> list[dict[str, str]]:
    """Validate the saved library strictly: reject rather than clip."""
    if not isinstance(value, list) or len(value) > MAX_USER_FORMATS:
        raise ValueError("Invalid format library")
    seen_ids: set[str] = set()
    names: set[str] = set()
    result = []
    for entry in value:
        if not isinstance(entry, dict):
            raise ValueError("Invalid format")
        format_id, name = entry.get("id"), entry.get("name")
        if (not isinstance(format_id, str) or not _ID.fullmatch(format_id) or format_id in seen_ids
                or not isinstance(name, str) or not name.strip()
                or len(name.strip()) > MAX_FORMAT_NAME_CHARS):
            raise ValueError("Invalid format")
        clean_name = name.strip()
        if clean_name.casefold() in names:
            raise ValueError("Duplicate format name")
        seen_ids.add(format_id)
        names.add(clean_name.casefold())
        result.append({"id": format_id, "name": clean_name, **_clean_texts(entry)})
    return result


def coerce_user_formats(value: object) -> list[dict[str, str]]:
    """Load-grade recovery keeps valid entries from a partly malformed file."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for entry in value:
        try:
            result = normalize_user_formats([*result, entry])
        except ValueError:
            continue
    return result
