---
version: alpha
name: "Me/Them Recorder"
description: "Local-first Windows desktop meeting recorder with a warm studio-console identity."
colors:
  primary: "#f2b34a"
  on_primary: "#26221b"
  record: "#e5533d"
  pause: "#e8a33d"
  vu_green: "#57c98d"
  vu_amber: "#f0a544"
  vu_red: "#e5533d"
  me: "#f0a544"
  them: "#5eb0e5"
  danger: "#b94949"
  indigo_accent: "#4f46e5"
typography:
  sans:
    fontFamily: "\"IBM Plex Sans\", \"Segoe UI\", system-ui, -apple-system, sans-serif"
  mono:
    fontFamily: "\"IBM Plex Mono\", ui-monospace, \"Cascadia Mono\", \"Segoe UI Mono\", Consolas, monospace"
rounded:
  DEFAULT: "8px"
  sm: "6px"
  md: "8px"
  lg: "12px"
  full: "999px"
spacing:
  section-gap: "18px"
  page-max: "100%"
components:
  button: { }
  card: { }
  dialog: { }
  dropdown: { }
  disclosure: { }
  toast: { }
  input: { }
---

# Me/Them Recorder Design System

> Model B: this file mirrors the canonical runtime tokens in
> `frontend/src/styles/theme.css` — it never invents values. When a system
> decision changes, update both in the same changeset.

## Overview

### Creative North Star

A two-channel recording desk in a warm studio: instrument panels, a lit
phosphor-amber lamp for actions, record-red strictly for capture, VU green /
amber / red for signal honesty, and silk-screened mono labels (ME / THEM /
REC) as the identity. Everything else stays quiet.

### Product context and register

- **Audience and primary job:** a candidate or note-taker capturing a Call
  (mic + system audio) on Windows and extracting transcript, summary, answers,
  or — new — live interview suggestions.
- **Target market(s) and evidence:** global desktop users; 15 UI locales. No
  Japan-market domain evidence exists, so Japanese is a locale (ja), not a
  market gate: no era calendar, no Japan-specific data flows.
- **Locale(s) and language policy:** en, ru, de, es, fr, pt, zh, ja, ko, tr,
  it, pl, uk, id, vi. Every user-facing string lives in
  `frontend/src/lib/i18n/locales/`; the backend emits locale-agnostic
  `{key, params}` only. English identifiers and comments in code.
- **Usage scene:** Windows 11 desktop, pywebview window, min 900×640;
  recorder centre column ~540px at 1100×760. Dense but calm; keyboard-first
  transport (global hotkeys, Space).
- **Register:** product. No marketing surfaces.
- **Memorable signature:** the conversation disc — a record whose centre is
  the transport and whose ring is drawn by the two voices (ME outward, THEM
  inward, one turn for the whole meeting); the same picture, small, marks
  each meeting in History. A connected headset puts headphones on the record:
  the outline says Windows sees it, the light that the recording uses it.
  Decorative motion parks under reduced motion;
  the trace itself keeps drawing.
- **Restraint:** red means capturing and nothing else; readiness is a small
  out-of-flow dot, not a badge; one running plate per channel; no pills that
  shift rows.
- **Anti-references:** generic indigo SaaS dashboards (kept only as the opt-in
  `data-style="indigo"` look); acid-green-on-black hacker themes; broadsheet
  hairline newspaper grids.
- **Token ownership/runtime mapping:** `frontend/src/styles/theme.css` is
  canonical. This file mirrors its values and rationale; drift is resolved in
  favor of `theme.css` plus the strongest shared component.

## Colors

Studio console, two themes × two styles. Dark: desk `#17140f`, panels
`#201c16` / `#29241c`, ink `#efe8da`, dim `#a79c8a`, hairlines `#3a342a`.
Light: desk `#efece5`, panels `#f6f4ee` / `#e2ded4`, ink `#26221b`.
The lamp (`--accent #f2b34a`, ink on lamp `--on-accent #26221b`) is the only
primary action color; `--accent-ink` speaks accent on surfaces per theme
(`#f2b34a` dark, `#8a5a10` light for AA). Indigo style swaps the lamp to
`#4f46e5` with system fonts and softer radii. Speakers: me warm amber
(`#f0a544` / `#8a5a10` light), them cool blue (`#5eb0e5` / `#26639a` light).
Semantic text tokens: success / warning / danger / info per theme.
Hover discipline: quiet fill for rows, strong fill for chrome, accent
hairlines for framed controls; danger vocabulary uses `--danger-*`, never
record-red, outside transport/close/exit.

## Typography

IBM Plex Sans for display + body (full 15-locale coverage), IBM Plex Mono for
timecode, silk-screen labels, and data readouts. Scale: micro 10, caption 11,
control 12, body 13, subheading 15, heading 18, page-title 20, display 34.
Prose tightens as it grows (`--tracking-head -0.014em`, body `-0.01em`); mono
labels carry `--tracking-label 0.1em` uppercase. Interview answers render at
the subheading step (15px) so the speakable suggestion dominates its details.
Sentence case, plain verbs; controls say what happens ("Save preparation",
"Get answer", "Retry saving").

## Layout

Shell: TopBar + Sidebar + content; no permanent right column. Each moment
shows only its own tools: before recording the meeting name and "them" sit
under the disc and importing is a quiet link; during capture the live strip
and transcript own the centre; an open meeting carries its title, meta and
actions in the header and the player in a full-width bottom bar. Background
work lives in the titlebar activity pill; failures needing a click sit in a
banner above the content. Content ~800px at 1100×760 scrolls
(`overflow-y: auto`, `safe center`); live mode morphs to a compact top
transport with the drawer filling the rest. The one right column is the
Recorder's 320px Interview rail, shown only while an interview session is
visible; ordinary live recording keeps a single full-height transcript pane.
The primary Get/Cancel action lives in `.interview-controls` outside the
`.interview-body` scroller. Transport wraps at minimum widths; live-off
keeps natural height. Scroll ownership is per-pane:
the `LivePanel` list and the `InterviewPanel` body scroll independently
(headers never shrink, bodies take `flex: 1`); ancestors are never resized to fit a table.
Layout stability: stable button geometry (`.ask-slot min-width`), no
width-shifting pills, reserved indeterminate shimmer instead of fake 0%.

## Elevation & Depth

One card level (`.panel`: translucent film in dark, frame only in light) and
one recessed level (`.panel-well`). Shadows `--shadow` / `--shadow-soft`.
Dialogs veil with a 0.62 black backdrop. No elevation for routine rows.

## Shapes

Consoles are squared off: sm 6px controls, md 8px cards, lg 12px large
surfaces, full pills/dots. Indigo style softens to 8/12/16.

## Components

### Foundational visual states

Default, hover, focus-visible halo (`.focus-halo`, never sliced by drawer
overflow — composers sit inside bordered footers), active one-step-deeper,
disabled 0.45 opacity, busy keeps geometry (spinner swaps in place), inline
`notice` tones for warning/error with recovery actions. Decorative motion
dies under `prefers-reduced-motion` and the app Animations switch
(`motion-off`); meters, spinners, and state colors always keep working.

### Buttons and actions

`.btn` base × emphasis (`.btn-primary` lit lamp, `.btn-ghost` framed,
`.btn-danger` separated danger) with `.btn-icon` / `.btn-sm` / `.btn-block`
modifiers. Destructive actions stay visually apart from safe primaries;
ConfirmHost owns confirmations with the least-destructive focus.

### Navigation and data display

Sidebar: view-only tabs on top, Settings in the footer; the capture mode as
four tiles, set-once groups (Transcription, AI helper) folded into summary
lines; workspace tabs signal readiness with a small dot beside the label.
The meeting canvas is two cards whose headers share one height and hairline
(transcript toolbar | rail tabs, the open tab underlined with the lamp);
toolbars inside them use frameless text and icon controls.
History is a grouped ledger (recency heads with counts), not a data grid:
no selection model, no pagination contract. Provenance chips name the model.

### Forms and overlays

Fields pair `.eyebrow` labels with `aria-invalid` / `aria-describedby`
inline errors; values are preserved across failures; first-invalid focus on
submit; no per-keystroke autosave for preparation; textareas `resize: none`.
Single-selects use the authored `Dropdown.svelte` popup (viewport-flipped,
keyboard/type-ahead, authored because popup geometry is contractual).
Disclosures are `Expandable` (animated grid-rows, inert while closed) or
native `<details>` for content lists. Dialogs use the shared `Dialog.svelte`
focus stack (trap, inert background, Escape, focus restore).

### Iconography

Lucide, stroke icons at 12–18px with text labels except universally
understood transport glyphs; icon-only controls carry accessible names.

The app icon is a cassette on the dark desk plate: a cream shell, an amber
ME reel and a blue THEM reel, and a small record-red dot. Small sizes (16–32
px) drop the dot and the tape guide so the two reels stay legible. Sources:
`frontend/src/assets/logo.svg` and `logo-small.svg`.

### Motion

`--dur-fast 0.15s` for feedback, `--dur-med 0.28s` for small layout moves;
springs, fades, and meters keep their own timing. Mount entrances
(`.mount-fade` 0.18s) replay per view switch. Motion communicates state
(latch snap, ignition wave, answer unfold) — never routine decoration.

Speaker separation uses one broad phosphor waveform in the cassette scene's
existing footprint. Three translucent contours overlap and fade without a
viewfinder or a separate analyzer panel. The canonical `--diarization-wave-low`,
`--diarization-wave-mid` and `--diarization-wave-high` roles in `theme.css`
derive from the current accent, background and dim ink. The waveform conveys
indeterminate processing, not measured audio, speaker identity or completion.
Recognition retains the existing cassette. Reduced/off motion parks a visible
waveform frame while status and Cancel keep working.

### Content and data visualization

Product voice: specific, consequence-led, no apologies. Numbers use tabular
mono; model lines name the real provider model plus real usage only.
Streaming renders the answer's light Markdown as text (bold key phrases,
bullet lists, `code`; selectable, no raw JSON, no
reasoning, no unsafe HTML) and never steals scroll or selection.

## Do's and Don'ts

- **Do:** keep one canonical primitive per behavior (Dropdown, Dialog,
  Expandable, Toasts/feedback) and extend it through named variants.
- **Do:** preserve user input across every failure; Retry belongs next to the
  error it recovers.
- **Don't:** add a screen-local button/dialog/toast/select look when a shared
  one exists.
- **Don't:** spend record-red, motion, or a new accent on non-transport,
  non-state meaning.

## Compact Ghost surface (alpha.339)

Keep recording, opacity and shortcuts in one compact header; input pass-through
and exit use labelled icons. Both answer tiers remain selectable together or
separately without changing generation. Answer content drives window height;
transcript length stays inside its scroll pane. Keep provider routing in
preparation. The background surface alone carries alpha; text stays opaque.
The document canvas stays transparent from first paint and ordinary background
belongs to `.app`; changing an opaque canvas later fails native Qt composition.

Ghost readability/shortcuts (alpha.340): background alpha never fades foreground
text. A theme-matched text halo (`theme.css:--ghost-text-halo`) protects glyph
edges; buttons and segmented/opacity controls retain local opaque surfaces,
including legible neutral disabled states. This does not certify arbitrary
backgrounds as WCAG-conforming: very busy content at 20% still competes with text.
Keep the help binding visible on its button (default Alt+9). The shortcut sheet
shows only nine short bindings, all at once; expand height temporarily if needed.
All status/explanation and answer metadata belongs under the small information
icon. Keep exceptional capture/hotkey errors visible outside that information
popover. The user's chosen panel opacity remains unchanged.
