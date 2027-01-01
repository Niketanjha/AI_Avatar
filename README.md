# AI Avatar 🗣️✨

**Android voice companion with a lip-synced talking avatar — speak to her and she talks back.**

On-device speech recognition + Claude AI + on-device neural voice, streamed in real time into a lip-synced digital human. Everything except the LLM runs locally on the phone.

| Piece | Tech | Where it runs |
|---|---|---|
| 👂 Speech recognition | [Moonshine](https://github.com/usefulsensors/moonshine) base + [Silero VAD](https://github.com/snakers4/silero-vad) via [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | On-device |
| 🧠 Brain | [Claude](https://www.anthropic.com/) (Haiku 4.5 / Sonnet 5 / Opus 4.8, streaming) | Cloud |
| 🗣️ Voice | [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) neural TTS via sherpa-onnx (11 voices) | On-device |
| 🧑 Avatar | [Duix Mobile SDK](https://github.com/duixcom/Duix-Mobile) — lip-synced digital human | On-device |

**Latency design:** Claude streams tokens → replies are chunked into sentences → Kokoro synthesizes each sentence in streaming chunks → audio is pushed live into the avatar's lip-sync. The avatar starts talking ~4 seconds after you stop, while the model is still writing.

In-app dropdowns switch the **Claude model**, **voice**, and **avatar** at runtime (persisted).

---

## Requirements

- **Physical arm64 Android phone**, Android 10+ (the Duix SDK ships arm-only native libs — emulators won't work), ideally 6GB+ RAM
- Android Studio / SDK with **NDK 25.x** and **CMake 3.18.1** (for the `duix-sdk` native build)
- JDK 21, adb
- Python 3 (for the one-time local model server)
- An [Anthropic API key](https://platform.claude.com/) (~$0.001 per spoken turn on Haiku)

## Setup

### 1. Clone & configure the API key

```bash
git clone git@github.com:Niketanjha/AI_Avatar.git
cd AI_Avatar
```

Create/edit `local.properties` (gitignored — never commit it) and add:

```properties
sdk.dir=/path/to/Android/Sdk
anthropicApiKey=sk-ant-your-key-here
```

### 2. Download the models (one-time, ~1.1GB total)

Model binaries are not in the repo. Download into `device-models/`:

```bash
mkdir -p device-models/duix && cd device-models/duix

# Duix avatar runtime + avatars (served to the app over HTTP, see step 4)
curl -LO --retry 30 --retry-all-errors https://github.com/GuijiAI/duix.ai/releases/download/v1.0.0/gj_dh_res.zip
curl -LO --retry 30 --retry-all-errors https://github.com/duixcom/Duix.mobile/releases/download/v2.0.1/Lily.zip
curl -LO --retry 30 --retry-all-errors https://github.com/duixcom/Duix-Mobile/releases/download/v1.0.0/bendi3_20240518.zip

cd ..

# Moonshine ASR (extract, keep the folder)
curl -LO --retry 30 --retry-all-errors https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-moonshine-base-en-int8.tar.bz2
tar xjf sherpa-onnx-moonshine-base-en-int8.tar.bz2 && mv sherpa-onnx-moonshine-base-en-int8 moonshine-base

# Kokoro TTS (extract, keep the folder)
curl -LO --retry 30 --retry-all-errors https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-en-v0_19.tar.bz2
tar xjf kokoro-en-v0_19.tar.bz2
```

Verify the zips/tarballs fully downloaded (`unzip -t <file>` / `tar tjf <file>`) — GitHub release downloads sometimes truncate; the app caches whatever it receives.

### 3. Build & install

```bash
./gradlew installDebug
```

Launch the app once (this creates its storage folders), then close it.

### 4. Push models to the phone

**ASR + TTS via adb (fast, USB):**

```bash
adb push device-models/moonshine-base/. /storage/emulated/0/Android/data/com.example.avatar/files/models/moonshine-base/
adb push device-models/kokoro-en-v0_19/. /storage/emulated/0/Android/data/com.example.avatar/files/models/kokoro/
```

**Avatars via the local model server** (the app downloads them itself on first launch):

```bash
# Terminal 1 — serve the avatar zips
cd device-models/duix && python3 -m http.server 8000 --bind 127.0.0.1

# Terminal 2 — tunnel the phone's localhost:8000 to your PC over USB
adb reverse tcp:8000 tcp:8000
```

The server URL is `BuildConfig.MODEL_BASE_URL` (default `http://127.0.0.1:8000`) — for production, host the zips on a CDN and build with `-PmodelBaseUrl=https://your-cdn/...`.

### 5. Run

Open the app **and keep it on screen** during first-run setup (some OEM Android skins, e.g. ColorOS, freeze backgrounded apps mid-download). It fetches and unpacks the avatar (~seconds over USB), loads the models, then shows:

```
LLM: Claude ready · ASR: ready · Voice: Kokoro
```

Tap **Start talking**, grant the mic permission, and have a conversation. All models install **once** — later launches load from local storage; only Claude needs network.

## Usage

- **Start talking** — hands-free voice loop (VAD detects when you finish speaking)
- **Text field** — typed conversation
- **Dropdowns** — switch Claude model / Kokoro voice / avatar (enabled when idle; persisted)
- **Test speak** — plays a canned clip to verify avatar lip-sync

## Project structure

```
app/src/main/java/com/example/avatar/
├── PocViewModel.kt        # pipeline state machine + settings (the core)
├── MainActivity.kt        # Compose UI
├── llm/                   # TutorLlm interface, CloudLlm (Claude), persona prompt
├── tts/                   # TtsEngine interface, KokoroTts (streaming), PlatformTts, WavUtil
├── asr/                   # VoiceRecognizer (Moonshine + Silero VAD)
├── avatar/                # DuixAvatar (all Duix SDK usage isolated here)
├── audio/                 # AudioCapture (16kHz mic + echo cancellation)
├── setup/                 # first-run avatar download
└── text/                  # SentenceChunker (LLM stream → sentences)
duix-sdk/                  # Duix Mobile SDK source module (patched for AGP 9)
context/                   # architecture & progress docs
backend/                   # AvatarLLM Brain — FastAPI server (separate Python project, see below)
```

## Backend (`backend/`)

`backend/` holds **AvatarLLM Brain**, a FastAPI + LangGraph service that will replace the app's direct Claude calls (personas, guardrails, memory, streamed replies, no API key on the device). It is a separate Python project with its own docs — start with `backend/project-overview.md`.

**The app is not wired to it yet** — it still calls Claude directly, so you don't need the backend to run the app.

To run it (needs Docker and [uv](https://docs.astral.sh/uv/)):

```bash
cd backend
cp .env.example .env    # then set ANTHROPIC_API_KEY and JWT_SECRET
make up                 # api + postgres + redis, runs migrations
curl http://localhost:8000/readyz
make check              # lint + types + unit tests
```

The backend API and the avatar model server in step 4 above both use port **8000**. Don't run them at the same time, or serve the models on another port and build with `-PmodelBaseUrl=http://127.0.0.1:8001`.

## Gotchas (hard-won)

- **sherpa-onnx JNI callbacks must be explicit `object : Function1<...>`**, never Kotlin lambdas — Kotlin 2.x invokedynamic lambdas lack the method sherpa's JNI looks up (instant native crash).
- **Use the `static-link-onnxruntime` sherpa AAR** (in `app/libs/`) — the regular one collides with duix-sdk's own `libonnxruntime.so`.
- **Use `127.0.0.1`, not `localhost`**, in the model server URL — Android's resolver intermittently fails the literal name.
- **Duix audio contract:** 16kHz mono PCM16, each pushed segment ≥ ~1s or lip-sync won't trigger.
- The baked-in API key (`BuildConfig`) is fine for personal use only — move it behind your own server before distributing.

## Roadmap

- Barge-in (interrupt the avatar by speaking)
- Custom persona prompts
- More avatars (Leo / Oliver / Sofia from the Duix releases)
- Optional ElevenLabs voice backend

## Credits

[Duix Mobile](https://github.com/duixcom/Duix-Mobile) · [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) · [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [Moonshine](https://github.com/usefulsensors/moonshine) · [Silero VAD](https://github.com/snakers4/silero-vad) · [Anthropic Claude](https://www.anthropic.com/)

Check each project's license before commercial use (Duix has its own licensing terms for avatars).
