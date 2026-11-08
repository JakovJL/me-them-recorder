# Interview fixes without a new conversation

Covers: INT-002, INT-004, INT-009, INT-014, INT-015.

## Primary success criterion

The owner clarified on 2026-11-06 that the main goal is for the answers,
as a whole, to sound more natural and fit the actual question better.
Read the question and the entire Quick/Full answer together. Compare old/new
outputs on question fit and natural spoken language separately, recording
better/same/worse and why. Keep the selected language/level, factual
boundaries and personal ownership intact.

Lists, bridge sentences, examples and length are chosen to help this answer;
a short complete conversational reply is valid. Formal format, latency and
the absence of the registered bugs are supporting checks, not sufficient
evidence of success. Include already useful questions as regression controls,
retain all repetitions and show complete examples rather than selected lines.

## Available evidence

The saved 2026-11-06 session contains 31 admissions, 62 original answer
requests, 60 finished answers and two cancelled Full requests. The private
fixture package is under
`build/polina-base-cv-audit-2026-11-06/regression-cases/`.
`prepare_regression_cases.py` in the parent directory creates it locally.
All 62 system-prompt references are checked against their SHA-256 prefixes;
user messages are copied exactly from the trace and hashed separately.
Recorded trace stage is retained: 60 requests captured payload messages and two captured messages before payload construction. The missing plain-JSON schema suffix in request 8 / Full is reconstructed from the old code, not presented as an observed wire byte. Before prompt changes, all 62 frozen builder messages matched the shared production builder. The package contains private preparation and must remain untracked.

The improved transcript must not replace the original live input. A later
clarification is a separate scenario, explicitly labelled as new input.
The older `tools/interview_replay.py` reconstructs archived speech/tails;
that reconstruction is not a byte-exact substitute for these trace fixtures.

## Verification order

1. **Local regression of the application path.** Feed synthetic equivalents
   of the observed provider responses through the real parsing, retry,
   streaming and Quick-to-Full handoff. Include a dangling bridge, important
   points in details, a complete short answer, cancellation, empty content,
   stream reset and an ordinary standalone Full. Do not force every valid
   short answer to have bullets. This proves deterministic application
   behavior without recording, microphones or provider calls.
2. **Controlled model comparison.** After the owner's explicit authorization,
   use the original private requests as a baseline and replace only the
   intended instructions. Preserve the original preparation, selected files,
   conversation, suggestion history, model and reasoning level. A continuing
   Full must receive its newly generated Quick, not the obsolete saved one.
   Do not overwrite the meeting or the original fixtures.
3. **Session replay.** After isolated cases pass, replay all 31 admissions in
   order, carrying forward the new suggestion history. Include the original
   gaps between partial speech and later clarifications as a separate local
   event replay. This detects repetition and old-question effects that an
   isolated single question does not reveal.
4. **Acceptance boundary.** Report deterministic checks and model observations
   separately. Replaying saved text cannot prove microphone quality, native
   Ghost geometry, conferencing capture exclusion or behavior on other PCs.
   A new conversation can add later evidence; its availability is not a
   prerequisite for starting these fixes.

## Repair packages and acceptance

| Package | Recorded cases | Required result |
|---|---|---|
| Quick completeness, BUG-074 | 4, 10, 13, 22, 23, 28; details in 8, 15, 21 | No finished main answer promises missing points; important text is visible in the main Quick and remains available to Full |
| Answer language, BUG-073 | 4 plus English control questions | An English current question receives an English Quick and Full; explicit language preferences and other supported languages remain valid |
| Technical target, BUG-075/077 | 17, 28, 29, 30 | Resolve the current technical topic and explain the participating components; later clarification is assessed only after it enters the new input |
| Full relevance/evidence, BUG-066/067 | 11/13, 15/27, 9/31, 22/23/30 | Add relevant new content or leave the continuation empty; preserve training/unverified labels and personal ownership |
| Long silent Full, BUG-076 | 12, with 3 as a short-cancellation control | A bounded local fake transport verifies first-useful-content handling, cancellation and resource release without delaying or invalidating Quick |

The first authorized comparison uses 15 admissions: 4, 6, 8, 10, 13, 15, 17, 18, 22, 23, 24, 28, 29, 30, 31. Controls 6/18/24 represent already useful answers. This differs from the original targeted list to keep controls inside the same 30 baseline + 90 candidate logical-call budget and 180 actual HTTP cap; targeted cases 12/21/27 remain for later packages. Repeat difficult cases enough to distinguish a single lucky
answer from an improvement, while retaining complete failures and latency
figures. Only then broaden to the full saved session. No numeric pass rate is
claimed before those runs exist.

## State

- Alpha.380 first repair cycle is implemented locally: shared generation/replay,
  visible complete Quick, bounded repair, independent retry previews, optional
  shorter Full, qualified-evidence and follow-up instructions.
- Full local suite: 2369 passed / 4 Windows skips. Requirements: 71/46/61 passed.
  One read-only code review completed; confirmed retry, prefix-duplication,
  payload-hash, input-bound and session dry-run issues were corrected and retested.
- Owner authorized 30 baseline + 90 candidate answers, then another 24 answers
  on six questions inside the same cap. All 144 finished in 145 physical HTTP
  attempts (cap 180). No additional calls are made by report generation.
- The primary criterion is **not accepted**. Quick is complete and more direct;
  later API/UI and CI answers avoid volunteered counts/timings and have shorter
  Full text. Mock/smoke still fails, the follow-up call chain remains inconsistent,
  and training/unverified cases still appear as real/repeated personal incidents.
- Complete texts and individual better/same/worse judgments for every candidate
  repetition are private at
  `build/polina-base-cv-audit-2026-11-06/quality-comparison-alpha380/comparison-report.md`.
  Original results, fresh baseline, both source snapshots and every failure are
  retained. There were no failed generation results in these runs.
- BUG-074 and BUG-078…084 are fixed locally. BUG-066/067, BUG-073 and BUG-075…077
  remain open/in progress. English Auto did not switch to German on this set;
  the other language controls remain unrun.
- Historical context/provider options are not fully recorded. V1's
  messages_sha256 describes the builder, not the sent payload. V2 stores actual
  post-budget request events and separate builder/payload hashes, and labels
  absent model context as not_recorded. Initial-snapshot cases do not imply
  support for separately frozen budget-drop/adaptive-attempt fixtures.
- Silent-Full guard, late-speech UI, full 31-admission selector/state-machine
  replay and native/conferencing acceptance remain unfinished. No frontend
  change, release publication or push is included in this cycle.
