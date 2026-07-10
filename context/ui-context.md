# UI Context

## Theme

Dark-first, calm tutoring-app feel: the avatar and captions are the
focal point, so chrome stays minimal. Near-black surfaces, soft
layered panels for captions, and a single warm accent color used
sparingly for state indicators (mic/listening pulses, primary
actions). No visual clutter around the avatar viewport — it should
read as the "screen" the user is speaking to.

## Colors

Define these as Compose theme tokens (`Color` values in a
`Theme.kt` / `Color.kt`, exposed via `MaterialTheme.colorScheme`
or a custom `LocalTutorColors`). No hardcoded hex values in
Composables.

| Role                | Token               | Notes                                   |
| -------------------- | ------------------- | ---------------------------------------- |
| Page background      | `colorBgBase`        | Near-black                              |
| Avatar viewport bg   | `colorAvatarSurface` | Slightly lighter than base              |
| Caption surface      | `colorSurface`       | Layered panel behind captions           |
| Primary text         | `colorTextPrimary`   | High-contrast on dark                   |
| Muted text           | `colorTextMuted`     | Partial/interim transcript              |
| Accent (listening)   | `colorAccentListen`  | Mic-hot / listening pulse               |
| Accent (speaking)    | `colorAccentSpeak`   | Avatar-speaking indicator               |
| Error                | `colorStateError`    | Model load / pipeline errors            |
| Success              | `colorStateSuccess`  | First-run setup completion              |

## Typography

| Role          | Style                          |
| ------------- | ------------------------------- |
| Captions      | Rounded, legible sans, medium size, high line spacing |
| State labels  | Small, uppercase, letter-spaced (Listening/Thinking/Speaking) |
| Setup screen  | Standard Material body/title styles |

Use Compose `Typography` tokens rather than raw `TextStyle`
literals scattered through Composables.

## Shape / Corner Radius

| Context                  | Radius        |
| ------------------------- | -------------- |
| Caption bubble             | Large (pill-ish, rounded panel) |
| Mic/state indicator        | Fully rounded (circular)        |
| Setup / dialog surfaces    | Medium                          |

## Component Library

Jetpack Compose + Material 3. Custom components live under
`app/ui/components/` (e.g. `Caption`, `MicIndicator`). Prefer
Material 3 primitives (`Surface`, `Text`, `CircularProgressIndicator`
for model download progress) over hand-rolled equivalents unless
the avatar/caption UI has no Material equivalent.

## Settings Controls

- Collapsed by default behind a ⚙ text-glyph `IconButton` next to
  "Start talking" (material-icons is deliberately NOT a dependency).
- When expanded: two rows of equal-width dropdowns (Model / Voice,
  Ears / Avatar) plus a full-width "Test speak" button —
  `OutlinedButton` + `DropdownMenu` (`SettingDropdown` in
  MainActivity). The Voice list includes the "Piper (fast, gapless)"
  pseudo-voice alongside the Kokoro speakers.
- Enabled only when the pipeline is idle (`PocState.Ready`).

## Layout Patterns

- **PocScreen** (implemented 2026-07-10): full-bleed avatar render
  surface (`DUIXTextureView` in `AndroidView`; DUIXRenderer default
  CROP scale fills the screen). All chrome floats on top: a tiny
  diagnostics line pinned top (status-bar padded), and a bottom
  overlay column on a black vertical-gradient scrim holding captions,
  state label, collapsible settings, text input, and buttons.
  Overlay text uses fixed white-on-scrim colors (`ScrimText*` vals in
  MainActivity) — readable over any avatar, independent of app theme.
- Reply caption: max height 96dp, auto-scrolls to bottom as deltas
  stream in; transcript capped at 2 lines with ellipsis.
- **Captions**: single caption bubble, replaced in place as
  partial transcript → final transcript → tutor reply progress;
  never stack multiple captions.
- **State indicator**: one compact indicator that maps directly
  to `TutorState` (Listening / Transcribing / Thinking / Speaking /
  Error) — no separate ad hoc loading spinners elsewhere.
- **First-run setup**: simple centered column with progress bar(s)
  for model download, shown only until models are present locally.

## Icons

Material Icons (or a small custom icon set) for mic state
(mic / mic-off), avatar loading, and error states. Stroke-based,
consistent sizing: 20dp inline, 24dp for the primary mic/state
indicator.
