# Code Standards

## General

- Keep modules small and single-purpose; one adapter file per SDK.
- Fix root causes — do not layer workarounds over pipeline bugs
  (especially timing/latency issues; measure before patching).
- Do not mix unrelated concerns: audio I/O, model inference, and
  UI never share a file.

## Kotlin

- Coroutines + Flow for all async work; no callbacks exposed
  above the adapter layer (wrap SDK callbacks in `callbackFlow`).
- Every model adapter implements its package interface
  (`SpeechRecognizer`, `LanguageModel`, `SpeechSynthesizer`,
  `AvatarRenderer`, `VoiceActivityDetector`) — never expose SDK
  types in public signatures.
- Inference and audio processing run on `Dispatchers.Default` /
  `Dispatchers.IO` via `flowOn`; never block the main thread.
- All long-lived resources (`OrtSession`, recognizer engines,
  `AudioRecord`, Duix) have an explicit `close()` and are released
  when the owning scope cancels.
- Use sealed interfaces for state (`TutorState`) — no string or
  enum-plus-payload state modeling.
- Cancellation-safety: every streaming pipeline stage must behave
  correctly when its collecting coroutine is cancelled (barge-in
  cancels mid-sentence constantly).

## Compose / UI

- UI observes `TutorState` via `collectAsStateWithLifecycle()`;
  no business logic in Composables or the ViewModel.
- `AndroidView` is used only for the Duix render surface;
  everything else is pure Compose.
- Use theme tokens from `ui-context.md` — no hardcoded colors,
  sizes, or text styles in Composables.

## Audio

- Fixed formats: 16kHz mono PCM16 for capture/ASR/VAD and at every
  Duix boundary; Kokoro outputs 24kHz, Piper 22.05kHz — all
  resampling lives in `tts/WavUtil.kt` only.
- Capture always uses `VOICE_COMMUNICATION` source with explicit
  `AcousticEchoCanceler` and `NoiseSuppressor` enabled when available.
- Silero VAD frames are 512 samples @16kHz — do not resize buffers
  elsewhere in the pipeline to accommodate other stages.

## JNI / Native Interop

- sherpa-onnx callback APIs: pass explicit
  `object : Function1<...>` implementations, NEVER lambdas — Kotlin
  2.x compiles lambdas via invokedynamic, which lacks the specialized
  `invoke` method sherpa's JNI looks up (hard SIGABRT crash).
- Duix render surfaces (`DUIXTextureView`) are single-use; recreating
  a `DuixAvatar` requires a fresh view (Compose `key(...)` pattern).

## Secrets

- API keys live in `local.properties` (gitignored) surfaced via
  `BuildConfig` — never in source or version control. This is
  POC-grade; production keys must move server-side.

## Model Adapters

- Keep every SDK symbol inside its one adapter file (Duix →
  `DuixAvatar.kt`, Anthropic → `CloudLlm.kt`, sherpa-onnx →
  `KokoroTts.kt` / `PiperTts.kt` / `VoiceRecognizer.kt`). Verify
  exact method names against the installed SDK source before
  writing calls (the Duix push API was confirmed from source:
  `startPush`/`pushPcm`/`stopPush`, 16kHz mono PCM16).
- TTS engines implement `TtsEngine`; new backends (e.g. a cloud
  voice) are added as another implementation plus, if user-facing,
  a pseudo-voice entry in `PocViewModel.voices` — never by
  branching inside the pipeline.
- Model file paths are constants near the adapter that loads them;
  asset-vs-downloaded resolution is handled in one place, not
  per-adapter ad hoc.
- Prompt templates live in `GrammarPrompt.kt` only.

## Error Handling

- Adapter failures surface as `TutorState.Error` through the
  orchestrator — adapters throw/emit, the orchestrator translates.
- Model load failures at startup must produce an actionable error
  state (e.g. missing download), never a crash.

## File Organization

- `app/` — Compose UI + ViewModel only
- `core/audio/` — capture, playback, format conversion
- `core/pipeline/` — orchestrator, state, conversation turn types
- `core/text/` — sentence chunking
- `asr/`, `llm/`, `tts/`, `avatar/` — interface at package root,
  one implementation subpackage each
- `di/` — dependency wiring only
