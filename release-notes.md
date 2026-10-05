# Me/Them Recorder 0.1.0-alpha.277

Changes since **0.1.0-alpha.275**.

## Participation as a conversation score

- A clear speech/silence headline, large speaker shares and aligned speaker
  lanes use the available workspace width. The timeline shows real pauses,
  simultaneous speech and unreliable fragments on one common time axis.
- A short entrance unfolds the score and fills the share bars when the
  Participation tab is first opened for a meeting. Values are available
  immediately; returning to the tab, changing names or switching language
  does not replay the scene. Hidden tabs/documents stop the entrance.
- Reduced motion and app Animations off provide the complete static view.
  Lane clips avoid creating an animation layer for every transcript segment.
- The full-width metrics table has native row/column headers, wrapping names
  and keyboard scrolling. A speech-interval disclosure provides a chronological
  text alternative, including unreliable spans. Space scrolls these readouts
  without starting recording.
- New labels work in all 15 languages; percentages and counts follow the
  selected locale. All-unreliable and speakerless transcripts remain honest.
- Fixed the Participation panel collapsing to a narrow strip inside the
  workspace flex pane. Container queries now use the full available width.

Participation calculations, speaker colors, providers, saved files, analysis
prompts and exports are unchanged. No new dependencies or settings migration.
