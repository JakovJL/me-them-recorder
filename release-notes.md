# Me/Them Recorder 0.1.0-alpha.275

Changes since **0.1.0-alpha.273**.

## An optical search scene for Q&A

- A magnifying lens scans illustrative transcript strips as signals flow
  into a forming reply bubble in the Q&A tab. The scene remains active
  throughout the request, with a stable keyboard-accessible Cancel button.
- A new supported answer unfolds over 1.8 seconds, followed by its sources
  and model details. Data is available immediately; saved history, cancellation,
  errors and not-found results do not trigger the success effect.
- New submissions reveal the search card in long conversations once;
  progress updates preserve the reading position and focused control.
- Real multi-part progress uses the shared meter. Single or unknown requests
  have no fabricated percentage. All labels reuse the existing 15 locales.
- Reduced motion and app Animations off provide a static scene. Hidden or
  offscreen scenes pause, and closing the scene clears its subscriptions.

## Answers survive reopening a saved meeting

- Completed Q&A answers are saved immediately, before they appear. Leaving
  and reopening a saved meeting, or restarting the app, restores the chat
  without requiring a separate transcript save or summary autosave.
- Reopening during completion reads the newest chat, avoiding an older
  snapshot that could hide a just-completed answer. Cancelled requests cannot
  overwrite a newer answer; the 50-entry limit and six-exchange context remain.
- A failed disk write preserves the old chat file and the new answer in memory,
  with a warning in all 15 languages. Saving the transcript retries the write.

No provider changes, new settings or data migration. Questions still in flight
when their meeting is left retain the existing completion policy.
