# Interview answers built for speech (2026-11-06)

Real-provider text checks of the α.379 prompt (INT-004). The owner's four
Quick questions of 2026-11-06 were rebuilt from the saved sessions and
traces: the same conversation, history, preparation and knowledge files.
The rebuilt requests matched the traced ones byte for byte before the
prompt change. Quick ran on Cerebras `qwen-3.8-27b` (reasoning `medium`),
Full on OpenRouter `deepseek/deepseek-v4.1-flash` (reasoning `low`), one
request at a time. For the second and later questions of a meeting, the
earlier Quick suggestions were replaced with the new answers of the same
round, as a session on the new prompt would have shown them. Texts and the
replay script stay in the ignored `scratch/interview-spoken-answers-2026-11-06/`.

## Problem

Quick answers jumped from a 1–3 sentence opening straight into the bullets,
and the text joined parts of a sentence with dashes (an aside or a list
after "—"), which nobody says aloud. Before the change, 2 of 4 Quick answers
and 1 of 4 Full continuations had such dashes; the CV in the prompt carries
21 of them.

## Three prompt versions, 20 Quick answers each

| | 1: bridge + connector list | 2: stricter | 3: varied openings |
|---|---|---|---|
| Dash, semicolon or brackets in the answer | 0 | 0 | 0 |
| First bullet opens with "First" | 17 | 20 | 0 |
| Bullets opening with "Then" | 15 | 9 | 0 |
| Stock bridges ("A few things…", "There are a few parts…") | 3 | 8 | 0 |
| Bullet openings repeated within one meeting | 9 | 7 | 0 |
| Bridge sentence before the bullets | 16 | 20 | 17 |
| Number in the bridge differs from the bullets | 0 | 0 | 0 |

Version 1 listed connectors to use (First, Then, Also…), and version 2 made
them mandatory: the model opened almost every answer with "First… Then…",
which the owner rejected as a pattern. Version 3 (shipped) asks for bullets
that open the way a speaker moves on, mostly with the point's own subject
("On every merge request…", "When a test fails…", "For test data…"), First
and Then only for real steps, and no bridge or opening reused from a
previous suggestion. Of its 20 answers, one had a fact sentence instead of a
bridge, one a reason sentence, one a 27-word bridge. Average length stayed
about 100 words (today's answers before the change: 108). Every Quick answered
in one request, with the first content in 1–3 s.

## Full continuation (version 3, 4 runs)

All four stories start with "For example," and contain no dash, semicolon or
brackets.

## Not covered

No live call or Ghost run; answers in other languages were not checked.
