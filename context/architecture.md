# Architecture Context

## Stack

| Layer    | Technology                                          | Notes                                        |
| -------- | ---------------------------------------------------- | -------------------------------------------- |
| Language | Kotlin + Coroutines/Flow                             | AGP 9.2.1 built-in Kotlin (2.2.10)           |
| UI       | Jetpack Compose (Material 3)                         | Single screen + settings dropdowns           |
| ASR      | Moonshine base int8 via sherpa-onnx                  | + Silero VAD (bundled asset) for endpointing |
| LLM      | Claude via `com.anthropic:anthropic-java` (streaming) | Haiku 4.5 default; Sonnet 5 / Opus 4.8 selectable |
| TTS      | Kokoro (kokoro-en-v0_19) via sherpa-onnx             | Streaming chunks; PlatformTts fallback       |
| Avatar   | Duix Mobile SDK (source module `duix-sdk/`, patched for AGP 9) | Streamed PCM push (`startPush`/`pushPcm`) |
| Settings | SharedPreferences                                    | model / voice / avatar persisted             |

sherpa-onnx ships as `app/libs/sherpa-onnx-static-link-onnxruntime-*.aar`
(static-link variant — REQUIRED to avoid a duplicate `libonnxruntime.so`
collision with duix-sdk).

## System Boundaries

- `PocViewModel` — owns the pipeline state machine (`PocState`), the
  conversation loop, sentence pipelining, and settings. UI is dumb.
- `llm/` — `TutorLlm` interface; `CloudLlm` (only impl; Anthropic SDK).
  `TutorPrompt` holds the persona (SYSTEM) + `Turn` history type.
- `tts/` — `TtsEngine` interface (`canStream` capability flag);
  `KokoroTts` (streaming + WAV), `PlatformTts` (WAV fallback);
  `WavUtil` (parse/resample/pad, 16kHz PCM16 target).
- `asr/` — `VoiceRecognizer` (sherpa Vad + Moonshine OfflineRecognizer).
- `avatar/` — `DuixAvatar`: ALL Duix symbols quarantined here.
  `speakStream(Flow<ShortArray>)` (streamed push, 100ms chunks,
  padded to the 32000-byte lip-sync minimum) and `speakWav(path)`.
- `audio/` — `AudioCapture` (16kHz, 512-sample frames, AEC/NS).
- `setup/ModelSetup` — first-run download of Duix base config + avatar
  bundles via `VirtualModelUtil`, parametrized by avatar URL.
- `text/SentenceChunker` — LLM delta stream → sentences.

## Model / Asset Delivery

- **One-time install**: all models persist in app-private storage and
  load from disk at startup; only the LLM needs network per use.
- Dev serving: `python3 -m http.server 8000` in `device-models/duix/`
  + `adb reverse tcp:8000 tcp:8000`; app fetches via
  `BuildConfig.MODEL_BASE_URL` (default `http://127.0.0.1:8000`,
  override `-PmodelBaseUrl=...` — swap for CDN later). Use 127.0.0.1,
  not `localhost` (Android resolver flakiness).
- adb-pushed (staged in `device-models/`): Moonshine →
  `files/models/moonshine-base/`, Kokoro → `files/models/kokoro/`.
- Bundled in assets: Silero VAD (0.6MB), test WAV.
- Duix bundles land in `files/duix/model/<name>` (+ `tmp/<name>` tag).
- Secrets: `anthropicApiKey` in `local.properties` (gitignored) →
  `BuildConfig.ANTHROPIC_API_KEY`. POC-only; server-side for prod.

## Pipeline (per turn)

Mic → VAD endpointing → Moonshine transcript → Claude streaming deltas
→ `SentenceChunker` → per sentence: Kokoro `synthesizeStream` (24k→16k
chunk resample) → `DuixAvatar.speakStream` (live lip-synced push).
Consecutive sentences buffer into Duix's player, minimizing gaps.

## Invariants

1. No SDK type leaks outside its adapter file (Duix in `DuixAvatar`,
   Anthropic in `CloudLlm`, sherpa in `KokoroTts`/`VoiceRecognizer`).
2. Every model sits behind an interface (`TutorLlm`, `TtsEngine`) —
   backends swappable without touching pipeline logic.
3. No business logic in Composables; UI observes StateFlows only.
4. Audio is 16kHz mono PCM16 at every Duix/ASR boundary; conversions
   live in `WavUtil` / `AudioCapture` only.
5. Playback is sentence-pipelined and streaming — never wait for a
   full reply (or a full sentence WAV, on streaming engines).
6. sherpa-onnx JNI callbacks take explicit `object : Function1<...>`
   implementations, never lambdas (Kotlin 2.x indy lambdas crash JNI).
7. Duix render surfaces are single-use: a new `DuixAvatar` requires a
   new `DUIXTextureView` (Compose `key(avatar)` handles this).

## Known constraints

- Barge-in not implemented; mic is idle during avatar playback.
- ColorOS (test device) freezes backgrounded apps — first-run
  downloads/unzips need the app visibly foregrounded.
- Duix `play.end` fires at push-completion, not audible end; state
  label can lead actual audio slightly.
