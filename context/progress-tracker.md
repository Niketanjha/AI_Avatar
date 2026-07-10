# Progress Tracker

Update this file after every meaningful implementation change.

## Current Phase (session closed 2026-07-09 evening)

- **Full product loop working and verified on device**: voice →
  Moonshine ASR → Claude (streaming, model selectable) → Kokoro
  neural voice (streaming, speaker selectable) → Duix avatar
  (selectable, lip-synced live audio push). Settings dropdowns
  persisted. Gemma/on-device LLM removed. `project-overview.md` and
  `architecture.md` rewritten to match current reality.

## Current Goal / Next-session candidates

1. Barge-in (mic + VAD hot during playback, `avatar.interrupt()`).
2. Persona prompt for the companion character (Claude holds persona
   well — edit `TutorPrompt.SYSTEM`).
3. More avatars (Leo/Oliver/Sofia zips → `device-models/duix/` + one
   line in `PocViewModel.avatars`).
4. If voice expressiveness still short: ElevenLabs behind `TtsEngine`.
5. Before any distribution: move the Anthropic key server-side; wrap
   first-run setup in a foreground service (ColorOS freeze).

## Completed

- Android project scaffold (Gradle 9.4.1, AGP 9.2.1, Kotlin 2.2.10).
- Context spec files + CLAUDE.md (2026-07-09).
- **Phase 0** (2026-07-09): `duix-sdk` module copied into the project
  and patched for AGP 9 (compileSdk 34, ndkVersion 25.1.8937393,
  arm64-only, removed legacy variant API). App wired with
  `project(":duix-sdk")`, MediaPipe `tasks-genai:0.10.35`, sherpa-onnx
  1.13.4 AAR (static-link-onnxruntime variant in `app/libs/` — avoids
  colliding with duix's own libonnxruntime.so). INTERNET +
  RECORD_AUDIO permissions. `./gradlew assembleDebug` passes; APK
  ~120MB with all four native runtimes.
- **Phase 1 code**: `avatar/DuixAvatar.kt` (all Duix symbols isolated),
  `setup/ModelSetup.kt` (first-run download of gj_dh_res + bendi3 via
  VirtualModelUtil), `MainActivity` renders DUIXTextureView in an
  AndroidView with a "Test speak" button playing `assets/wav/test.wav`
  (16k mono, copied from the Duix demo).
- **Phase 2 code**: `llm/GemmaLlm.kt` (MediaPipe LlmInference +
  LlmInferenceSession, temp 0.3 / topK 40, streaming via callbackFlow),
  `llm/TutorPrompt.kt` (correct → explain → follow-up, Gemma turn
  markers, 4-turn history), typed-input UI path.
- **Phase 3 code**: `tts/PlatformTts.kt` (platform TextToSpeech →
  WAV) + `tts/WavUtil.kt` (parse/resample to 16kHz mono 16-bit,
  pad to ≥1.1s for Duix lip-sync minimum).
- **Phase 4 code**: `audio/AudioCapture.kt` (16kHz, 512-sample float
  frames, VOICE_COMMUNICATION + AEC/NS), `asr/VoiceRecognizer.kt`
  (sherpa-onnx Vad + Moonshine base int8; VAD does endpointing with
  0.8s trailing silence), hands-free loop in `PocViewModel`
  (Listening → Thinking → Speaking → Listening), mic permission flow.

## On-device setup (one-time, before first run)

1. Push the Gemma model (download `gemma3-1b-it-int4.litertlm` from
   HuggingFace/Kaggle — license-gated):
   `adb push gemma3-1b-it-int4.litertlm /storage/emulated/0/Android/data/com.example.avatar/files/models/`
2. Push Moonshine (already staged in the repo):
   `adb push device-models/moonshine-base/. /storage/emulated/0/Android/data/com.example.avatar/files/models/moonshine-base/`
3. First app launch downloads Duix base config + bendi3 avatar
   (~hundreds of MB, needs Wi-Fi); subsequent runs are offline.
4. Ensure an offline TTS voice (e.g. Google TTS English) is installed.

Note: run the app once before step 1–2 so the app-private
`Android/data/com.example.avatar/files/` directory exists.

## In Progress

- **Phase 1 checkpoint PASSED on device** (2026-07-09): bendi3 avatar
  renders and speaks the bundled test WAV with lip-sync (Duix
  AudioPlayer start → play finish confirmed in logcat). ASR loads
  ("ASR: ready" — Moonshine pushed to device). Remaining checkpoints
  blocked on the license-gated Gemma download (user).
- Model delivery now runs through a local HTTP server:
  `MODEL_BASE_URL` BuildConfig field (default `http://127.0.0.1:8000`,
  override with `-PmodelBaseUrl=...`), served from
  `device-models/duix/` via `python3 -m http.server 8000` +
  `adb reverse tcp:8000 tcp:8000`. Use `127.0.0.1`, not `localhost`
  (Android resolver intermittently fails the literal name).

## Post-POC iteration (2026-07-09, later)

- Avatar swapped to Lily (`Lily.zip`, 35MB) — matches the female TTS voice.
- Sentence pipelining implemented (`SentenceChunker` + 3-stage
  producer/synthesizer/speaker in `runTurn`): avatar starts speaking
  sentence 1 while the LLM writes sentence 2. Emoji/symbols stripped
  before TTS.
- Plain-chat prompt replaced grammar tutor (1B was unreliable at the
  tutoring task; chat quality is good).
- **Cloud LLM added**: `llm/TutorLlm` interface with two backends —
  `CloudLlm` (Claude Haiku 4.5 via `com.anthropic:anthropic-java`,
  streaming, ~$1 per 1000 turns) and `GemmaLlm` (on-device fallback).
  Backend chosen at startup: cloud iff `anthropicApiKey=` is set in
  `local.properties` (surfaced as `BuildConfig.ANTHROPIC_API_KEY`;
  gitignored). Trade-off accepted: cloud mode requires network.

## Voice upgrade (2026-07-09, later)

- **Kokoro neural TTS** added via sherpa-onnx (`tts/KokoroTts.kt` behind
  new `TtsEngine` interface; `PlatformTts` is the fallback when the
  model isn't on-device). Model `kokoro-en-v0_19` (354MB incl.
  espeak-ng-data — sherpa-onnx bundles the G2P, resolving the
  phonemizer open question) pushed to app `files/models/kokoro/`,
  staged in `device-models/kokoro-en-v0_19/`.
- Voice: `SPEAKER_ID = 2` (af_nicole, soft/breathy) at speed 0.92.
  Change the constant in KokoroTts.kt to try others (1 = af_bella
  warm, 3 = af_sarah, 7/8 = British female).
- Kokoro outputs 24kHz float; resampled to Duix's 16kHz PCM16 via
  `WavUtil.resamplePcmTo16kWav`.
- If still not expressive enough: ElevenLabs cloud adapter behind the
  same `TtsEngine` interface is the quality ceiling (paid, per-char).

## Streaming TTS (2026-07-09, later)

- Root cause of speech lag: Kokoro fp32 synthesizes slower than
  real-time on the phone CPU, and the pipeline waited for each full
  sentence WAV before playback.
- Fix: `KokoroTts.synthesizeStream()` (sherpa `generateWithCallback`,
  chunks resampled 24k→16k) → `DuixAvatar.speakStream()`
  (`startPush`/`pushPcm` in 100ms chunks/`stopPush`, silence-padded to
  the 32000-byte minimum). Pipeline uses the streaming path when
  `TtsEngine.canStream`; WAV path kept for platform TTS. Kokoro
  numThreads 2→4. Verified: Speaking state ~4s after send, while the
  LLM reply is still streaming.

## Post-POC observations (2026-07-09)

- Voice loop verified end to end; ASR mishears casual speech at times
  (expected) — tune VAD/silence params or try clearer speech distance.
- Grammar-tutor prompt replaced with plain-chat prompt for model
  testing: plain conversation quality is good; the tutoring task
  needs few-shot examples or LoRA to be reliable on a 1B model.
- Fixed: CancellationException from "Stop talking" was surfacing as
  a UI error (never catch cancellation as failure).
- TTS may read emojis the model emits; consider stripping non-speech
  characters before synthesis.

## Settings dropdowns + Gemma removal (2026-07-09, later)

- **On-device Gemma LLM fully removed** (user decision — cloud only):
  `GemmaLlm.kt` deleted, MediaPipe tasks-genai dependency dropped
  (~27MB APK savings), 584MB model file deleted from the phone.
  `CloudLlm` is the sole `TutorLlm`; missing API key surfaces as a
  status hint.
- **Settings dropdowns** (persisted in SharedPreferences): Claude
  model (Haiku 4.5 / Sonnet 5 / Opus 4.8 — applies per request),
  Kokoro voice (all 11 speakers — applies to next sentence), and
  avatar (Lily / Bendi — `selectAvatar` re-downloads if missing via
  the local server, releases DUIX, and recreates it; the Compose
  `key(avatar)` block recreates the single-use render surface).
  Avatar swap verified both directions on device (~3s when cached).
- Model install model: everything is **one-time** — avatars, Kokoro,
  Moonshine persist in app storage across restarts and app updates;
  the HTTP server is only hit when a selected avatar isn't cached.

## UI overhaul: full-screen avatar (2026-07-10)

- `PocScreen` rewritten from a stacked Column (avatar was squeezed
  into a small strip) to the overlay layout from `ui-context.md`:
  full-bleed `DUIXTextureView` (DUIXRenderer's default CROP scale
  fills the screen), captions + state + controls float over a
  bottom black gradient scrim (fixed white-on-scrim text colors,
  theme-independent), tiny diagnostics line pinned top.
- Settings (Model/Voice/Ears/Avatar dropdowns + Test speak) are
  collapsed behind a ⚙ toggle next to "Start talking" (text glyph —
  material-icons is not a dependency). Reply caption capped at
  96dp, auto-scrolls; transcript max 2 lines.
- Verified on device via screenshot: avatar full-screen, controls
  legible, Start talking enabled.

## Phone re-setup after data wipe (2026-07-10)

- The app's `files/` dir was wiped (reinstall/clear) — all
  adb-pushed models were gone, which disabled "Start talking"
  (`asrReady=false`). Re-pushed from `device-models/`: moonshine-base,
  sensevoice, whisper-small, and Kokoro — note Kokoro now lives at
  `files/models/kokoro-multi/` (pushed from
  `device-models/kokoro-multi/`; the old `kokoro/` dir is obsolete).
  Re-ran `adb reverse tcp:8000 tcp:8000`. Duix bundles re-download
  themselves via the model server.

## Inter-sentence silence investigation + pipeline fix (2026-07-10)

- User-reported 10–20s dead air between sentences. Instrumented every
  stage boundary (logcat tag `PipeTiming`, left in the code).
- **Findings** (measured on device, same test prompt):
  - Duix acquitted: `play.end` fires at true audible end (earlier
    "fires at push-completion" note was wrong for this bundle).
  - sherpa's Kokoro `generateWithCallback` is NOT streaming per chunk —
    all audio for a text unit arrives in one burst at the END of that
    unit's synthesis (callback granularity = whole text segment).
  - Kokoro multi int8 synthesizes at **~2.2–2.6× slower than
    real-time** on the Oppo (4 threads). numThreads=6 is WORSE
    (~2.8–3.3×, contention with the Duix render thread) — keep 4.
  - Old pipeline synthesized whole sentences with zero lookahead →
    gap = full synthesis time of the next sentence (matched: 14–34s).
- **Fix** (in `runTurn` streaming path + `SentenceChunker.clauses()`):
  clause-sized synthesis units (split at commas/semicolons/dashes,
  min 4 / max 16 words), synthesize-ahead into a `Channel(8)` PCM
  queue, and ONE continuous Duix push session per reply (single
  play.end wait; per-segment 1s-padding eliminated).
- **Result**: gaps now ~4–10s per clause (was 10–20s per sentence),
  pipeline fully dense (synth never idles). Remaining gaps are purely
  the 2.3× synthesis deficit — cannot be pipelined away on-device.
- **Open**: to reach gapless speech, either (a) a faster TTS model —
  Piper/VITS via the same sherpa `OfflineTts` runs well above
  real-time on phone CPUs at lower voice quality, (b) cloud TTS
  (ElevenLabs) behind `TtsEngine`, or (c) prompt Claude for shorter
  replies to shrink total dead air. Kokoro-multi is already int8;
  kokoro-en-v0_19 (fp32, bigger) would be slower, not faster.

## Piper TTS added as selectable fast voice (2026-07-10)

- `tts/PiperTts.kt`: VITS/Piper engine via the same sherpa `OfflineTts`
  API (`OfflineTtsVitsModelConfig`), model `en_US-hfc_female-medium`
  (22.05kHz, single speaker, numThreads=2), staged in
  `device-models/piper/`, pushed to `files/models/piper/`.
- Wired as a **pseudo-voice** in the existing Voice dropdown
  ("Piper (fast, gapless)", sentinel id -1) — Kokoro voices untouched;
  `PocViewModel.activeTts()` routes each turn to the selected engine.
  Both engines load at startup (status: "Voice: Kokoro + Piper").
- **Measured (same test prompt): Piper runs ~5x FASTER than
  real-time** (e.g. 861ms compute for 4.5s audio). Entire 21.7s reply
  synthesized by +7.9s; playback continuous start to finish —
  **zero inter-clause gaps**. First audio +3.1s (LLM-latency bound).
- Trade-off: Piper's voice is flatter than Kokoro; Hindi routing is
  skipped for Piper (English-only model). User picks per preference:
  Kokoro = prettier voice with gaps, Piper = plain voice, gapless.

## Gotcha: sherpa-onnx JNI callbacks × Kotlin 2.x (fixed 2026-07-09)

- Passing a Kotlin **lambda** to `OfflineTts.generateWithCallback` crashes
  with SIGABRT: sherpa's JNI looks up the specialized method
  `invoke([F)Ljava/lang/Integer;`, but Kotlin 2.x compiles lambdas via
  invokedynamic (`$$ExternalSyntheticLambda0`) which only has the generic
  `invoke(Object)Object` → `NoSuchMethodError` → JNI abort.
- Fix: pass an explicit `object : Function1<FloatArray, Int>` (real class,
  specialized method generated). Applies to ANY sherpa callback API used
  from Kotlin 2.x (alternative: compile with `-Xlambdas=class`).

## Known POC issues

- Duix `play.end` fires when PCM push completes, not when audible
  playback ends — UI returns to Ready while the avatar is still
  talking. Hook the real playback-finished signal later.
- ColorOS (Oppo) freezes the app when not foreground/screen-off,
  which suspends first-run model unzip. Keep the app on screen during
  setup, or wrap setup in a foreground service later.

## Next Up

1. Verify Phase 1 checkpoint on device (avatar lip-syncs test WAV).
2. Verify typed turn (Phase 2+3) and voice loop (Phase 4).
3. Then post-POC: sentence pipelining, barge-in, Kokoro TTS swap.

## Open Questions

- ~~LiteRT-LM Kotlin API~~ → resolved: MediaPipe `tasks-genai:0.10.35`;
  API verified from the AAR (`LlmInference.createFromOptions`,
  `LlmInferenceSession.generateResponseAsync(ProgressListener)`).
- ~~Duix audio-push method names~~ → resolved from SDK source:
  `startPush()` / `pushPcm(byte[])` / `stopPush()`, `playAudio(wavPath)`
  (16kHz mono 16-bit; segments must be ≥ ~1s / 32000 bytes).
- Gemma output quality zero-shot on 1B — may need LoRA fine-tune
  (JFLEG/Lang-8) after POC evaluation.
- Phonemizer choice for Kokoro (espeak-ng JNI vs ported Misaki) —
  deferred until Kokoro replaces platform TTS post-POC.
- Duix avatar download size/speed from GitHub releases on device —
  confirm the bendi3 URL works from the app (demo uses the same one).

## Architecture Decisions

- Interface-per-model design; Duix symbols quarantined in
  `DuixAvatar.kt`, MediaPipe in `GemmaLlm.kt` (see `architecture.md`).
- POC uses platform TextToSpeech instead of Kokoro (swap later behind
  `PlatformTts`'s call site); whole-reply synthesis, no sentence
  pipelining; mic muted during avatar playback (no barge-in yet).
- Moonshine base int8 (~275MB) is adb-pushed, not bundled — keeps the
  APK ~120MB and build-deploy iteration fast. Silero VAD (0.6MB) is
  bundled in assets.
- sherpa-onnx consumed as a prebuilt AAR (GitHub release, not on
  Maven Central); static-link-onnxruntime variant chosen deliberately
  to avoid a duplicate-libonnxruntime packaging conflict with duix-sdk.
- Portrait-locked activity (POC shortcut: DUIX attach is one-shot;
  rotation would recreate the render surface).

## Session Notes

- 2026-07-09: Full POC pipeline implemented and compiling. The
  original Duix-Mobile checkout was left untouched; the copied module
  lives at `AvatarLLM/duix-sdk/`. Plan file:
  `~/.claude/plans/graceful-swinging-hopcroft.md`.
