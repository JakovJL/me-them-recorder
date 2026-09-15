# Product roadmap: local knowledge base for conversations

Status: proposed roadmap. This document records product direction; it does not
change the current implementation contract.

> **Revision note (2026-09-12).** Written early in the alpha; since then the
> project shipped several of this roadmap's Stage 1/Stage 2 items in a different
> shape. Current status, per section:
>
> - Stage 1 «make history useful»: automatic saving, full-text history search,
>   Markdown export, global hotkeys, and source-audio retention/re-transcribe
>   are **shipped**. A derived SQLite/FTS index is **not** built — history is
>   still an O(N) JSON scan (see PLANS.md «Технические заметки»); the local MCP
>   server (Stage 2 item 4) shipped first, in stdio form.
> - Stage 2 «knowledge layer»: the read-only MCP server is **shipped**
>   (`mcp/`, registered from Settings). Cross-meeting Q&A, the actions board,
>   project digests, and persistent people/glossary remain **open ideas** in
>   this document; root `PLANS.md` holds the newer user-request list (history
>   age filter, meeting tags, recent Q&A questions, glossary UX rework +
>   AI-draft, timecode→audio seek, auto-send research) and the cross-meeting
>   index note from «Технические заметки».
> - Stage 3 (sync/teams/monetization): unchanged, still deferred.
>
> This file stays as the long-term product-direction record; working priorities
> live in root `PLANS.md`. Update this note when another item ships.

## Product direction

Move Me/Them Recorder from a recorder with transcription into a local,
searchable knowledge base for conversations:

> Record a conversation, get a durable memory of what was said, decided, and
> promised — locally and privately.

The product should preserve its local-first promise. Audio and transcripts stay
on the user's computer by default. Cloud transcription, summaries, and Q&A
remain explicit user actions with visible privacy and cost information.

## Product lessons to borrow from Wispr Flow

Borrow the packaging, not the account or subscription model:

- sell the outcome instead of the underlying speech-to-text engine;
- explain the product with a small number of clear usage scenarios;
- show concrete limits, storage, privacy, and platform behavior;
- use comparison tables and FAQs to answer objections before they block use;
- make the first successful result require as few manual steps as possible;
- present integrations as a way to make the user's existing knowledge useful.

## Roadmap

### Stage 1 — make history useful

Goal: a completed recording becomes a reliable, searchable artifact.

1. **Automatic transcript saving after Stop**

   Save the final transcript and source metadata after successful final
   transcription. Keep summary and cloud analysis as separate optional actions.
   A visible saved state and retry path are required.

2. **Global full-text search**

   Search across all meetings, transcript segments, summaries, decisions,
   tasks, questions, names, and tags. A result should show the meeting, speaker,
   excerpt, and timestamp, and open the matching transcript position.

3. **Tags and lightweight collections**

   Start with manual tags and collections such as `Project X`, `Client`,
   `Interview`, and `Personal`. Automatic classification can follow once real
   usage data shows which categories are stable.

4. **One-click meeting export**

   Export a Markdown package containing the transcript, summary, decisions,
   tasks, questions, chapters, and timestamp references.

5. **Global recording hotkey**

   Add a configurable Windows hotkey for starting and stopping a Call recording
   from the tray without opening the main window.

### Stage 2 — add a knowledge layer

Goal: users return to the application to retrieve and act on accumulated
conversation knowledge.

1. **Q&A across all meetings**

   Answer questions over the selected corpus, not only the current transcript.
   Every answer must include evidence with the meeting, speaker, and timestamp.
   If evidence is insufficient, return a clear not-found result.

2. **Actions board**

   Collect extracted tasks into one editable list with owner, due date, source
   meeting, timestamp, and a manual status such as `open`, `done`, or
   `dismissed`.

3. **Project digest**

   Summarize recent decisions, open tasks, unresolved questions, and changes for
   a selected project or collection.

4. **Local MCP or read-only API**

   Expose saved meetings to local tools such as Claude or ChatGPT without
   requiring a separate hosted knowledge service. The first version should be
   read-only and protected by an explicit local authorization mechanism.

5. **Persistent people and glossary support**

   Improve continuity for names, jargon, and speaker labels across meetings.
   Start with explicit user confirmation and manual correction. Do not silently
   merge uncertain speaker identities.

### Stage 3 — optional sync, teams, and monetization

Goal: add scale without taking away the local-first core.

- optional encrypted sync between devices;
- team spaces with roles, permissions, and shared glossaries;
- team digests and shared action tracking;
- integrations with Notion, Slack, Linear, and similar tools;
- a paid Knowledge plan for sync, corpus-wide AI, and team capabilities.

Local recording, local transcription, and basic local history should remain
available without requiring a hosted account. No data should be uploaded as a
side effect of enabling a paid feature.

## Recommended technical shape

Do not replace the existing file history immediately:

```text
output/*.json  -> source of truth and backward-compatible export
knowledge.db  -> derived local search/index database
frontend      -> search, filters, evidence navigation, and actions UI
```

The first index can use SQLite FTS5 and be rebuilt from `output/*.json` when
needed. Existing `Segment` objects, transcript formats, retry behavior, and
saved-meeting compatibility should remain intact. The database is a cache and
index, not a second competing source of truth.

Reuse where possible:

- `output/*.json` and `load_saved_meeting` for indexing;
- existing history metadata and transcript navigation;
- `Segment` timestamps and speaker names for evidence;
- existing analysis schemas for tasks, decisions, questions, and chapters;
- background jobs, generation tokens, and bounded provider behavior;
- existing i18n and bridge event patterns;
- tray behavior for the recording hotkey and quick capture flow.

## First implementation slice

The first vertical slice should be deliberately small:

1. Save the final transcript automatically after a successful Stop flow.
2. Build a derived FTS index from existing meeting JSON files.
3. Add global search with timestamp navigation.
4. Add manual tags and a Markdown export package.
5. Add regression coverage and update the frontend/backend/architecture docs
   when the implementation contract changes.

This slice tests the central product hypothesis before investing in a full
knowledge graph, embeddings, synchronization, or team infrastructure.

## Deliberately deferred

Do not prioritize these before the first slice proves its value:

1. Real-time Room transcription with continuous diarization.
2. A proprietary cloud backend and account system.
3. A custom RAG, embedding, or model-training infrastructure.
4. macOS/Linux ports while the capture and packaging stack is Windows-specific.
5. Automatic cross-meeting speaker identity merging without explicit user review.
6. Enterprise compliance claims or team administration before there is demand
   and an appropriate security/compliance basis.

## Decision record

This roadmap was formed from the current Me/Them Recorder architecture, the
Wispr Flow pricing-page review, and an independent product review requested
from DeepSeek V4 Flash through `cmdc`. The common recommendation was to start
with automatic saving, global search, evidence-linked retrieval, and portable
exports, while preserving local storage and existing transcript compatibility.
