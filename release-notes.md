# Me/Them Recorder 0.1.0-alpha.346

Changes since **0.1.0-alpha.344**.

- Interview/Ghost answers the question that was actually asked: each press sends the interviewer's related speech and the gray live fragment separately, the model resolves the whole question in the same request, and Ghost shows "Understood as …" before the answer streams. A candidate's "uh-huh" in the interviewer's pause no longer cuts the question in half.
- Answers may build plausible details when the preparation has nothing ready, but keep stated projects, employers, dates, stack and number categories intact.
- Full now develops the finished Quick answer instead of writing an independent one: it waits for Quick up to 5 seconds, then runs on its own if Quick is late, failed or was cancelled. A corrected Quick is flagged "Refined answer".
- A new request no longer shows the previous answer as if it were the new one: the older text stays visible once, labelled "Previous answer" or "Previous attempt", and an interrupted text is marked "Not finished".
- Each Interview meeting keeps a local trace (`<stem>.interview.trace.jsonl`) that links every press to the captured question, the provider request and the displayed answer. It follows the saving choice, is deleted with the meeting, and never leaves the computer.
- Cancel really stops summary, Q&A and Interview requests: the provider connection is closed instead of waiting for the next streamed line. Background summary and Q&A chips have a Cancel button, also on another meeting, during a recording and in History; both chips show at once when both jobs run. A Q&A answer that finishes while another meeting is open is saved to its own meeting's chat instead of being discarded.
- Interview/Ghost Stop releases the live engine for a fresh manual Start without waiting for the final live drain or a full offline replay. Source audio saves independently in the background, following the existing saving preference.
- Background save failures retain their recording buffers, show Retry in Ghost and the normal window, and protect exit/deletion. Older save completion and runtime callbacks cannot replace a new capture.
- Prepare restores saved CV, position, instructions and language after Interview → Call → Interview. Unsaved edits and rejected-save input remain intact.
- Start visibly reflects stopping or an independently running transcription instead of appearing available and doing nothing.
- Choosing the Interview mode on Parakeet, Whisper or Groq now switches transcription to the streaming Nemotron model and says so (with Nemotron missing, it offers the download first); picking a non-streaming model while in Interview returns the mode to Call with a notice. Previously Interview silently disappeared on those engines.
- History cards show Copy, Rename and Delete again: they stay visible (quiet until the row is hovered or focused) instead of appearing only on hover, which the desktop window did not always deliver.

Local verification uses simulated capture/runtime/persistence, a local socket server for cancellation and real browser UI. A live interview rehearsal, physical microphone/loopback, GPU reload and conferencing acceptance remain pending.
