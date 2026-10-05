# Me/Them Recorder 0.1.0-alpha.273

Changes since **0.1.0-alpha.270**.

## A new summary creation scene

- A conversation-to-document scene reflects real sending, reasoning, writing,
  merging and finalizing stages. The scene and Cancel keep their identity
  across streaming updates, and reasoning remains selectable and scrollable.
- Writing keeps the conversation cards active, with flowing signals and
  recurring line reveals, including when the model has no reasoning stream.
- Connecting curves follow both moving paper edges through rotation, drift
  and phase changes, keeping the cards visibly attached to the document.
- Phase transitions open the cards, press the writing sheet, and merge three
  pages. A successful summary unfolds over 1.8 seconds with sequential section
  reveals; ready data is available immediately. Saved results, cancelled or
  failed refreshes do not replay the success effect.
- Reduced motion and app Animations off stop the connection tracking loop;
  hiding the document pauses it and closing the scene cleans it up.

No new interface strings, provider changes or settings/data migration.
