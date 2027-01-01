# AI Avatar 🗣️✨

**Android voice companion with a lip-synced talking avatar — speak to her and she talks back.**

On-device speech recognition + Claude AI + on-device neural voice, streamed in real time into a lip-synced digital human. Everything except the LLM runs locally on the phone; the LLM is reached through this repo's own backend, so the app carries no API key.

| Piece | Tech | Where it runs |
|---|---|---|
| 👂 Speech recognition | [Moonshine](https://github.com/usefulsensors/moonshine) base + [Silero VAD](https://github.com/snakers4/silero-vad) via [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | On-device |
| 🧠 Brain | `backend/` (FastAPI + LangGraph) → [Claude](https://www.anthropic.com/), streaming; personas, safety checks, memory | Your PC / server |
| 🗣️ Voice | [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) neural TTS via sherpa-onnx (11 voices) | On-device |
| 🧑 Avatar | [Duix Mobile SDK](https://github.com/duixcom/Duix-Mobile) — lip-synced digital human | On-device |

**Latency design:** the backend starts the reply model while its safety check is still running and streams the reply sentence by sentence → Kokoro synthesizes each sentence in streaming chunks → audio is pushed live into the avatar's lip-sync, while the model is still writing.

In-app dropdowns switch the **persona** (Companion / English Tutor / Counsellor), **voice**, and **avatar** at runtime (persisted).

---

## Requirements

- **Physical arm64 Android phone**, Android 10+ (the Duix SDK ships arm-only native libs — emulators won't work), ideally 6GB+ RAM
- Android Studio / SDK with **NDK 25.x** and **CMake 3.18.1** (for the `duix-sdk` native build)
- JDK 21, adb
- Python 3 (for the one-time local model server)
- Docker and [uv](https://docs.astral.sh/uv/) to run the backend, and an [Anthropic API key](https://platform.claude.com/) **for the backend only** (it goes in `backend/.env`, never in the app)

## Setup

### 1. Clone & start the backend

```bash
git clone git@github.com:Niketanjha/AI_Avatar.git
cd AI_Avatar

cd backend
cp .env.example .env    # then set ANTHROPIC_API_KEY and JWT_SECRET
make up                 # api + postgres + redis on PC port 8000, runs migrations
curl http://localhost:8000/readyz
cd ..
```

Create/edit `local.properties` (gitignored — never commit it) with the SDK path only. The app needs no API key:

```properties
sdk.dir=/path/to/Android/Sdk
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

# Kokoro TTS, multi-language int8 (extract, rename the folder)
curl -LO --retry 30 --retry-all-errors https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-int8-multi-lang-v1_0.tar.bz2
tar xjf kokoro-int8-multi-lang-v1_0.tar.bz2 && mv kokoro-int8-multi-lang-v1_0 kokoro-multi
```

Other voices are optional. Each one appears in the Voice dropdown once its
folder is on the phone (`app/src/main/java/com/example/avatar/tts/Voices.kt`
lists the folder names and the files each needs).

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
adb push device-models/kokoro-multi/. /storage/emulated/0/Android/data/com.example.avatar/files/models/kokoro-multi/
```

**Avatars via the local model server** (the app downloads them itself on first launch):

```bash
# Terminal 1 — serve the avatar zips on PC port 8001 (the backend owns 8000)
cd device-models/duix && python3 -m http.server 8001 --bind 127.0.0.1

# Terminal 2 — tunnel the phone's localhost:8000 to that server over USB
adb reverse tcp:8000 tcp:8001
```

The server URL is `BuildConfig.MODEL_BASE_URL` (default `http://127.0.0.1:8000`, as seen from the phone) — for production, host the zips on a CDN and build with `-PmodelBaseUrl=https://your-cdn/...`.

### 5. Connect the phone to the backend

```bash
# The phone's localhost:8080 → the backend on your PC's port 8000 (USB)
adb reverse tcp:8080 tcp:8000
```

`adb reverse` rules are dropped when the cable is unplugged or adb restarts — run both again then. The backend URL is `BuildConfig.BRAIN_BASE_URL` (default `http://127.0.0.1:8080`). Over Wi-Fi or with a hosted backend, build with `-PbrainBaseUrl=http://<host>:<port>` instead.

### 6. Run

Open the app **and keep it on screen** during first-run setup (some OEM Android skins, e.g. ColorOS, freeze backgrounded apps mid-download). It fetches and unpacks the avatar (~seconds over USB), loads the models, then shows:

```
Backend: Companion · ASR: Moonshine · Voice: Kokoro
```

If the first part reads `Backend: not reachable at http://127.0.0.1:8080 — is it running?`, start the backend and re-run the `adb reverse` line from step 5; the app tries again on the next turn.

Tap **Start talking**, grant the mic permission, and have a conversation. All models install **once** — later launches load from local storage; only the backend needs network.

## Usage

- **Start talking** — hands-free voice loop (VAD detects when you finish speaking)
- **Text field** — typed conversation
- **Dropdowns** — switch persona / Kokoro voice / avatar (enabled when idle; persisted). Switching persona starts a new conversation.
- **Test speak** — plays a canned clip to verify avatar lip-sync

## Project structure

```
app/src/main/java/com/example/avatar/
├── PocViewModel.kt        # pipeline state machine + settings (the core)
├── MainActivity.kt        # Compose UI
├── llm/                   # TutorLlm interface, BrainLlm (backend chat stream), BrainAuth (device sign-in)
├── tts/                   # Voices (the voice list), SherpaTts (streaming engine), PlatformTts, WavUtil
├── asr/                   # VoiceRecognizer (Moonshine + Silero VAD)
├── avatar/                # DuixAvatar (all Duix SDK usage isolated here)
├── audio/                 # AudioCapture (16kHz mic + echo cancellation)
├── setup/                 # first-run avatar download
└── text/                  # SentenceChunker (sentence → clause-sized TTS units)
duix-sdk/                  # Duix Mobile SDK source module (patched for AGP 9)
backend/                   # AvatarLLM Brain — FastAPI server the app talks to (separate Python project, see below)
```

## Backend (`backend/`)

`backend/` holds **AvatarLLM Brain**, the FastAPI + LangGraph service every reply comes from: personas, guardrails (crisis and injection checks), conversation memory, an audit log, and the only copy of the Anthropic API key. It is a separate Python project with its own docs — start with `backend/project-overview.md`.

The app registers itself with the backend on first use (an anonymous device identity, kept in app-private storage and excluded from backups) and then sends each transcript to `POST /v1/chat`, reading the reply as a stream of sentences.

Setup step 1 starts it. Useful while developing:

```bash
cd backend
make check                                   # lint + types + unit tests
uv run pytest -m integration                 # needs the compose stack
uv run python -m tests.perf.latency_compare --help   # speed + quality comparison of settings (spends API money)
```

## Gotchas (hard-won)

- **sherpa-onnx JNI callbacks must be explicit `object : Function1<...>`**, never Kotlin lambdas — Kotlin 2.x invokedynamic lambdas lack the method sherpa's JNI looks up (instant native crash).
- **Use the `static-link-onnxruntime` sherpa AAR** (in `app/libs/`) — the regular one collides with duix-sdk's own `libonnxruntime.so`.
- **Use `127.0.0.1`, not `localhost`**, in the model server URL — Android's resolver intermittently fails the literal name.
- **Duix audio contract:** 16kHz mono PCM16, each pushed segment ≥ ~1s or lip-sync won't trigger.
- **The phone reaches the PC only through `adb reverse`** in the USB setup: "Backend: not reachable" after re-plugging the cable almost always means the two `adb reverse` rules are gone.
- The app talks to the backend over plain HTTP in this setup (localhost through USB). Use HTTPS before hosting the backend anywhere else.

## Roadmap

- Barge-in (interrupt the avatar by speaking)
- Custom persona prompts
- More avatars (Leo / Oliver / Sofia from the Duix releases)
- Optional ElevenLabs voice backend

## Credits

[Duix Mobile](https://github.com/duixcom/Duix-Mobile) · [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) · [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [Moonshine](https://github.com/usefulsensors/moonshine) · [Silero VAD](https://github.com/snakers4/silero-vad) · [Anthropic Claude](https://www.anthropic.com/)

Check each project's license before commercial use (Duix has its own licensing terms for avatars).
