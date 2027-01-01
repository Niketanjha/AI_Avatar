<h1 align="center">AI Avatar</h1>

<p align="center">
  <b>An Android voice companion with a lip-synced talking avatar. Speak to her and she talks back.</b>
</p>

<p align="center">
  <img alt="Platform: Android 10+" src="https://img.shields.io/badge/platform-Android%2010%2B-3DDC84?logo=android&logoColor=white">
  <img alt="Kotlin 2.2" src="https://img.shields.io/badge/Kotlin-2.2-7F52FF?logo=kotlin&logoColor=white">
  <img alt="Jetpack Compose" src="https://img.shields.io/badge/UI-Jetpack%20Compose-4285F4?logo=jetpackcompose&logoColor=white">
  <img alt="Python 3.12" src="https://img.shields.io/badge/backend-Python%203.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="Pull requests welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen">
  <a href="LICENSE"><img alt="License: MIT-style, non-commercial" src="https://img.shields.io/badge/license-MIT--style%20(non--commercial)-blue"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#backend">Backend</a> ·
  <a href="#troubleshooting">Troubleshooting</a> ·
  <a href="#contributing">Contributing</a>
</p>

<table align="center">
  <tr>
    <td align="center"><img src="screenshots/conversation.jpg" width="170" alt="Main screen: the avatar with the reply shown as a caption"><br><sub>Conversation</sub></td>
    <td align="center"><img src="screenshots/personas.png" width="170" alt="Settings open with the persona menu: English Tutor, Counsellor, Companion"><br><sub>Personas</sub></td>
    <td align="center"><img src="screenshots/voices.png" width="170" alt="Voice menu listing English and Hindi voices"><br><sub>Voices</sub></td>
    <td align="center"><img src="screenshots/avatars.png" width="170" alt="Avatar menu: Lily and Bendi"><br><sub>Avatars</sub></td>
    <td align="center"><img src="screenshots/avatar-bendi.png" width="170" alt="The Bendi avatar speaking a reply"><br><sub>A second avatar</sub></td>
  </tr>
</table>

---

## Overview

AI Avatar turns a phone into a face-to-face conversation partner. Speech recognition, the voice and the avatar all run on the phone. Only the language model is remote, and the app reaches it through this repository's own backend, so **the app carries no API key**.

## Features

- **Hands-free conversation.** Voice activity detection notices when you stop speaking; no push-to-talk.
- **Lip-synced avatar.** Speech is streamed into a [Duix](https://github.com/duixcom/Duix-Mobile) digital human as it is generated.
- **Three personas**, switchable at runtime: Companion, English Tutor and Counsellor.
- **English, Hindi and Hinglish.** Hindi sentences are routed to a Hindi voice automatically.
- **On-device speech.** Recognition ([Moonshine](https://github.com/usefulsensors/moonshine), with SenseVoice and Whisper as options) and neural voices ([Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), plus optional faster voices) run locally through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
- **Safety built in.** The backend checks every message for crisis and prompt-injection signals and checks replies before they are spoken.
- **Low latency.** The backend starts the reply model while its safety check is still running, and the app speaks each sentence as soon as it is cleared.

## How it works

```mermaid
flowchart LR
    subgraph Phone["Android phone"]
        direction LR
        MIC["Microphone"] --> VAD["Silero VAD"] --> ASR["Speech recognition<br/>Moonshine"]
        TTS["Neural voice<br/>Kokoro"] --> AVATAR["Duix avatar<br/>lip-sync"]
    end
    subgraph Server["backend/ (your PC or server)"]
        direction LR
        API["FastAPI<br/>POST /v1/chat"] --> CHECK["Safety checks"]
        API --> MODEL["Persona reply<br/>Claude"]
    end
    ASR -- "transcript" --> API
    API -- "cleared sentences (SSE)" --> TTS
```

| Piece | Technology | Runs |
|---|---|---|
| Speech recognition | [Moonshine](https://github.com/usefulsensors/moonshine) base + [Silero VAD](https://github.com/snakers4/silero-vad) via [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | On the phone |
| Brain | `backend/`: FastAPI + LangGraph → [Claude](https://www.anthropic.com/), streaming; personas, safety checks, memory, audit log | Your PC or server |
| Voice | [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) neural TTS via sherpa-onnx (12 voices, English and Hindi); optional faster voices | On the phone |
| Avatar | [Duix Mobile SDK](https://github.com/duixcom/Duix-Mobile) lip-synced digital human | On the phone |

The backend streams the reply sentence by sentence. The app cuts each sentence into clause-sized pieces, synthesizes them ahead of playback, and pushes the audio into the avatar's lip-sync while the model is still writing.

## Getting started

### Requirements

- **A physical arm64 Android phone**, Android 10 or newer, ideally with 6 GB+ RAM. The Duix SDK ships arm-only native libraries, so emulators do not work.
- Android Studio or the Android SDK with **NDK 25.x** and **CMake 3.18.1** (for the `duix-sdk` native build)
- JDK 21 and `adb`
- Python 3 (for the one-time local model server)
- Docker and [uv](https://docs.astral.sh/uv/) to run the backend
- An [Anthropic API key](https://platform.claude.com/) **for the backend only**. It goes in `backend/.env`, never in the app.

### 1. Clone and start the backend

```bash
git clone git@github.com:Niketanjha/AI_Avatar.git
cd AI_Avatar

cd backend
cp .env.example .env    # then set ANTHROPIC_API_KEY and JWT_SECRET
make up                 # api + postgres + redis on PC port 8000, runs migrations
curl http://localhost:8000/readyz
cd ..
```

Create or edit `local.properties` (gitignored; never commit it) with the SDK path only. The app needs no API key:

```properties
sdk.dir=/path/to/Android/Sdk
```

### 2. Download the models (one time, about 1.1 GB)

Model binaries are not in the repository. Download them into `device-models/`:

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

Other voices are optional. Each one appears in the Voice menu once its folder is on the phone; [`Voices.kt`](app/src/main/java/com/example/avatar/tts/Voices.kt) lists the folder names and the files each needs.

> [!TIP]
> Check that every archive downloaded completely (`unzip -t <file>` or `tar tjf <file>`). GitHub release downloads sometimes truncate, and the app caches whatever it receives.

### 3. Build and install

```bash
./gradlew installDebug
```

Launch the app once (this creates its storage folders), then close it.

### 4. Put the models on the phone

**Speech recognition and voice, over USB:**

```bash
adb push device-models/moonshine-base/. /storage/emulated/0/Android/data/com.example.avatar/files/models/moonshine-base/
adb push device-models/kokoro-multi/. /storage/emulated/0/Android/data/com.example.avatar/files/models/kokoro-multi/
```

**Avatars, through a local file server** (the app downloads them itself on first launch):

```bash
# Terminal 1: serve the avatar zips on PC port 8001 (the backend owns 8000)
cd device-models/duix && python3 -m http.server 8001 --bind 127.0.0.1

# Terminal 2: tunnel the phone's localhost:8000 to that server over USB
adb reverse tcp:8000 tcp:8001
```

### 5. Connect the phone to the backend

```bash
# The phone's localhost:8080 → the backend on your PC's port 8000 (USB)
adb reverse tcp:8080 tcp:8000
```

> [!NOTE]
> `adb reverse` rules are dropped when the cable is unplugged or adb restarts. Run both lines again after that.

### 6. Run

Open the app **and keep it on screen** during first-run setup; some Android skins (ColorOS, for example) freeze backgrounded apps mid-download. The app fetches and unpacks the avatar, loads the models, then shows:

```
Backend: Companion · ASR: Moonshine (English, fast) · Voice: Kokoro
```

Tap **Start talking**, grant the microphone permission, and have a conversation. The models install **once**; later launches load from local storage, and only the backend needs a network.

## Usage

| Control | What it does |
|---|---|
| **Start talking** | Hands-free voice loop. The app listens, detects when you finish, and replies. |
| **Text field** | Typed conversation. |
| **Gear icon** | Opens the menus: persona, voice, speech recognition engine, avatar. Choices are saved. Switching persona starts a new conversation. |
| **Test speak** | Plays a bundled clip to check the avatar's lip-sync. |

## Configuration

Both addresses are Gradle properties, read at build time:

| Property | Default | Purpose |
|---|---|---|
| `brainBaseUrl` | `http://127.0.0.1:8080` | Where the app reaches the backend. Over Wi-Fi or with a hosted backend, build with `-PbrainBaseUrl=http://<host>:<port>`. |
| `modelBaseUrl` | `http://127.0.0.1:8000` | Where the app downloads avatar bundles. For production, host the zips on a CDN and build with `-PmodelBaseUrl=https://your-cdn/...`. |

Backend settings (models, prices, limits) live in `backend/.env`; see `backend/.env.example`.

## Project structure

```
app/src/main/java/com/example/avatar/
├── PocViewModel.kt        # pipeline state machine + settings (the core)
├── MainActivity.kt        # Compose UI
├── llm/                   # TutorLlm interface, BrainLlm (backend chat stream), BrainAuth (device sign-in)
├── tts/                   # Voices (the voice list), SherpaTts (streaming engine), PlatformTts, WavUtil
├── asr/                   # VoiceRecognizer (speech recognition + Silero VAD)
├── avatar/                # DuixAvatar (all Duix SDK usage isolated here)
├── audio/                 # AudioCapture (16 kHz mic + echo cancellation)
├── setup/                 # first-run avatar download
└── text/                  # SentenceChunker (sentence → clause-sized voice units)
duix-sdk/                  # Duix Mobile SDK source module (patched for AGP 9)
backend/                   # AvatarLLM Brain: the FastAPI server the app talks to (separate Python project)
screenshots/               # images used in this README
```

## Backend

`backend/` holds **AvatarLLM Brain**, the FastAPI + LangGraph service every reply comes from: personas, guardrails (crisis and injection checks), conversation memory, an audit log, and the only copy of the Anthropic API key. It is a separate Python project with its own documentation; start with [`backend/project-overview.md`](backend/project-overview.md).

The app registers itself with the backend on first use (an anonymous device identity, kept in app-private storage and excluded from backups). It then sends each transcript to `POST /v1/chat` and reads the reply as a stream of sentences.

Useful while developing:

```bash
cd backend
make check                                   # lint + types + unit tests
uv run pytest -m integration                 # needs the compose stack
uv run python -m tests.perf.latency_compare --help   # speed + quality comparison of settings (spends API money)
```

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Model download failed (-1000): zip file download error` | The phone cannot reach the avatar file server. Start it (step 4) and run `adb reverse tcp:8000 tcp:8001`, then reopen the app. |
| `Backend: not reachable at http://127.0.0.1:8080 — is it running?` | Start the backend and run `adb reverse tcp:8080 tcp:8000`. The app tries again on the next turn. |
| Everything worked, then stopped after re-plugging the cable | The two `adb reverse` rules are gone. Run both again. |
| `… model not found … push it via adb first` | A speech or voice model folder is missing on the phone (a reinstall deletes them). Repeat step 4. |

Notes for anyone changing the code:

- **sherpa-onnx JNI callbacks must be explicit `object : Function1<...>`**, never Kotlin lambdas. Kotlin 2.x lambdas lack the method sherpa's JNI looks up, which crashes natively.
- **Use the `static-link-onnxruntime` sherpa AAR** (in `app/libs/`). The regular one collides with duix-sdk's own `libonnxruntime.so`.
- **Duix audio contract:** 16 kHz mono PCM16, and each pushed segment at least about 1 s long, or lip-sync does not trigger.
- **Use `127.0.0.1`, not `localhost`**, in the server addresses. Android's resolver intermittently fails the literal name.
- In this setup the app talks to the backend over plain HTTP (localhost through USB). Use HTTPS before hosting the backend anywhere else.

## Roadmap

- [ ] Barge-in (interrupt the avatar by speaking)
- [ ] Faster default voice on mid-range phones
- [ ] Custom persona prompts
- [ ] More avatars (Leo, Oliver, Sofia from the Duix releases)
- [ ] Optional cloud voice

## Contributing

Issues and pull requests are welcome. Before opening a pull request, please run the checks for the part you changed:

```bash
./gradlew testDebugUnitTest     # Android app
cd backend && make check        # backend: lint, types, unit tests
```

Keep secrets out of commits: `local.properties` and `backend/.env` are gitignored on purpose.

## Acknowledgements

[Duix Mobile](https://github.com/duixcom/Duix-Mobile) · [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) · [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [Moonshine](https://github.com/usefulsensors/moonshine) · [Silero VAD](https://github.com/snakers4/silero-vad) · [Anthropic Claude](https://www.anthropic.com/)

## License

Released under an MIT-style license **for non-commercial use only**; see [`LICENSE`](LICENSE). You may use, copy, modify and share the code for non-commercial purposes. Commercial use, including selling it or offering it as part of a paid product or service, requires a separate written license from the authors.

The license covers this repository's own code and documentation. Third-party components keep their own terms: the Duix Mobile SDK (which has its own licensing for avatars), sherpa-onnx, and every speech and voice model. Some voice models are trained on data licensed for non-commercial use only.
