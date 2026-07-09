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

- One row of three equal-width dropdowns (Model / Voice / Avatar)
  between the status line and the text input — `OutlinedButton` +
  `DropdownMenu` (`SettingDropdown` composable in MainActivity).
- Enabled only when the pipeline is idle (`PocState.Ready`).

## Layout Patterns

- **TutorScreen**: full-viewport avatar render surface
  (`DUIXTextureView` wrapped in `AndroidView`) with a caption
  overlay anchored near the bottom and a mic/state indicator
  docked below or overlaid on the caption area.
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
