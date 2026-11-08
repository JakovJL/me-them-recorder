# Interview quality repair from saved-session evidence

Date: 2026-11-06. Status: planned; product code unchanged.

Covers: INT-002, INT-003, INT-004, INT-005, INT-009, INT-014, INT-015.
Bugs: BUG-066, BUG-067, BUG-073, BUG-074, BUG-075, BUG-076, BUG-077.

## Goal and evidence

Make the answers, taken as a whole, more natural to say aloud and better
suited to the actual question, without requiring another conversation from
the owner. This is the owner's primary acceptance criterion, clarified on
2026-11-06. The observed defects identify obstacles to that outcome; fixing
their individual mechanics alone does not establish improved answer quality.
The 2026-11-06 saved-session audit established 31 admissions,
62 original answer requests and 60 completed suggestions. The exact private
cases, hashes and original preparation are in the ignored
`build/polina-base-cv-audit-2026-11-06/regression-cases/` directory. The
[validation strategy](../../testing/2026-11-06-interview-replay-validation.md)
defines the evidence boundary; the [implementation plan](../plans/2026-11-06-interview-quality-repair.md)
defines the work packages.

The owner requested this plan on 2026-11-06 and cannot conduct another
conversation now. A new conversation is not a prerequisite for these repairs.
This does not close the existing audio, conferencing or hardware acceptance.

## Primary quality criterion

For each comparison, read the whole current question and the whole spoken
answer, including the Quick-to-Full transition. Judge these dimensions:

| Dimension | What a successful answer does |
|---|---|
| Fit to the question | Answers its actual intent, scope and important qualifications directly; a comparison compares, an explanation explains, and a personal-experience question respects the available evidence |
| Natural spoken language | Sounds like a person answering in an interview, with connected thoughts and ordinary wording at the selected English level; avoids stock openings, lecture-like lists, forced transitions and mandatory anecdotes |
| Appropriate amount and form | Gives enough substance for this question; a simple question can have a short complete reply, while a complex one can develop its reasoning; bullets and examples are optional aids when they help |
| Coherence in the conversation | Adds something relevant without retelling what was already said; Full follows naturally from Quick or adds nothing when the answer is already sufficient |

Preserve accuracy and the owner's evidence boundaries throughout. A fluent
fabricated personal story is not an improvement. Previously agreed personal
style/language preferences remain active; remove unnecessary generic
formatting pressure rather than silently overriding those preferences.

The acceptance artifact must show old/new whole answers with reasons for
preferring one on question fit and naturalness. Valid JSON, bullet counts,
word counts, language checks and speed are supporting checks. They cannot
make a stiff or off-topic answer pass this primary criterion.

## Required behavior

1. **Complete Quick.** Important Quick content is in its main visible answer,
   including content the model incorrectly placed in `details`. A finished
   answer does not end with an unfulfilled introduction to a list. Complete
   short answers remain valid. A partial stream can remain visible while
   running, but failed validation never becomes a completed history entry or
   the successful basis of Full. Retrying is bounded and retains cancellation.
2. **Question language.** Explicit answer language remains authoritative;
   Auto follows the current question, not older speech, preparation or an
   incorrect Quick. A continuing Full uses the same question. Prompt-based
   language control is an instruction, not a proven multilingual detector;
   closure requires real-provider observations and language control cases.
3. **New, supported Full content.** Full may add a concise explanation instead
   of a personal story, and may remain empty when nothing new fits. Specific
   personal instructions marking facts or scenarios as unverified/training
   take precedence over first-person phrasing in an example note. A detailed
   source is not automatically stronger evidence than an explicit qualification.
   Training examples remain conditional examples. Previous suggestions stay
   distinct from actual speech and are retained in full.
4. **Technical target.** Resolve an ambiguous live term using the current
   question and immediate topic. Do not globally replace technical words or
   change a clear topic switch. An explanation of an integration names the
   participants, call directions and observed result. No tool-specific answer
   or candidate-specific biography is embedded in product code.
5. **First useful Full content.** The proposed first-content budget is 20 s,
   measured from entering Full answer generation after knowledge selection and
   the existing wait for Quick. JSON syntax, `resolved_question`, reasoning
   and keepalive bytes do not satisfy it. Nonempty parsed `answer`/`story`
   content satisfies it for the current stream attempt. Expiry aborts this Full connection and presents a
   retryable timeout while preserving Quick. It does not silently start a
   second provider or change global Summary/Q&A/selector timeouts. A healthy
   current stream can continue beyond 20 s after useful text starts. A stream
   reset or rejected final result re-arms only the remaining part of the
   original first-content budget; if that deadline has passed, fail before
   another attempt rather than starting a fresh 20-second budget. String and
   accepted string-array response fields must have consistent visible preview
   and final normalization. Parent cancellation still works after useful text.
6. **Speech after admission.** Preserve the frozen request. Indicate that
   interviewer text has changed since the last admission, and let the existing
   Get-answer action create a new request. Use a factual message about updated
   speech rather than claiming that its meaning necessarily changed. No
   automatic regeneration, extra model request or mutation of an in-flight
   Quick/Full pair. Manual clarification remains authoritative.

## Compatibility and boundaries

- Keep the persisted meeting and Interview sidecar formats, profile keys,
  public bridge method signatures and existing replay CLI behavior.
- Runtime speech-update status and timeout trace events can be additive.
  Old UI state lacking a new field must normalize to its inactive default.
- Text is rendered safely through `AnswerText`; copy/export keep the same
  spoken content. Full lead is not counted as a repeated continuation.
- Native capture and ASR algorithms, default model/provider, reasoning
  settings, vault contents and saved user preparation are outside this change.
- The late-speech indication is a small shared behavior in Interview/Ghost,
  not a screen redesign. New UI/error text belongs in all 15 locales.
- Public docs/tests contain only synthetic examples. Private fixtures,
  prompts, preparation, transcripts and original recordings remain untracked
  and are not given to an external coding reviewer.

## Acceptance

First establish a visible overall improvement in question fit and natural
spoken language on the saved questions, including control questions whose
original answers were already useful. Review candidate repetitions, not just
the single best output. For each case record better/same/worse separately
for question fit and naturalness, with a short explanation and the full
compared text. Summarize improvements, regressions and remaining weaknesses;
do not collapse them into a single formatting score. Material loss of a
question's scope or an unsupported personal claim prevents acceptance even
if the text sounds fluent. Mechanical fixes alone are not the completion gate.

Deterministic parsing, streaming, timeout and request-ownership tests must pass.
After explicit authorization for provider replay, compare the 15 targeted
admissions with the original inputs and then replay all 31 in order. Preserve
all failures and report time distributions, including cancelled/timed-out
requests. A good median does not hide a silent Full timeout. Changing the
question input to include a later clarification is reported as a different
scenario, not as a successful repair of the earlier request.

Exact model comparisons share the production message builder and generation
pipeline; full session/state-machine claims additionally require admission,
tier-worker, selection and persistence coverage in an isolated harness.
Do not label direct prompt sends as that integration proof.

Close only the individual bugs whose scenario and controls pass. Synthetic
tests do not establish factual accuracy of an answer or real audio quality.
Installed-Setup and conferencing acceptance remain separate from text replay.
