# Avatar Voice Companion (AvatarLLM)

## Overview

An Android app for natural spoken conversation with a lip-synced
talking avatar. The user speaks; on-device ASR transcribes, a cloud
LLM (Claude) streams a reply, on-device neural TTS (Kokoro) speaks it
through the Duix avatar with lip-sync. Originally scoped as a fully
offline English grammar tutor; the tutoring persona is parked and the
product is currently a general voice companion. Everything except the
LLM runs on-device.

## Goals

1. Natural, fast conversation: the avatar starts speaking within a few
   seconds of the user finishing, via LLM token streaming + sentence
   chunking + streaming TTS→avatar audio push.
2. Natural female voice — selectable per preference: Kokoro neural
   speakers (richer voice, audible inter-clause gaps on this
   hardware) or Piper (flatter voice, fully gapless, ~5x realtime).
3. High conversational quality at low cost (Claude Haiku 4.5 default,
   ~$0.001/turn; Sonnet/Opus selectable).
4. User-tunable: model, voice, and avatar switchable from in-app
   dropdowns, persisted across restarts.

## Core User Flow

1. App start: local models load from app storage (one-time install;
   avatar bundles auto-download via the dev model server if missing).
2. User taps "Start talking" and speaks; VAD endpoints the utterance,
   Moonshine transcribes.
3. Claude streams a short conversational reply (persona in
   `TutorPrompt.SYSTEM`).
4. Each completed sentence is synthesized by Kokoro and streamed into
   the avatar's lip-synced playback while later sentences are still
   being generated.
5. Loop continues; typed input is an alternative path. Dropdowns allow
   switching model/voice/avatar when idle.

## Scope

### In Scope (current)

- Android, physical arm64 device, portrait
- Cloud LLM: Claude via Anthropic SDK (streaming; Haiku 4.5 default,
  Sonnet 5, Opus 4.8 selectable)
- On-device: ASR (Moonshine / SenseVoice / Whisper via sherpa-onnx)
  + Silero VAD, TTS (Kokoro + Piper via sherpa-onnx, streaming,
  clause-pipelined), Duix avatar rendering
- Dev-time model delivery via local HTTP server + `adb reverse`
- Settings dropdowns (model / voice / avatar), persisted

### Out of Scope / Parked

- Grammar-tutor behavior (persona parked; 1B on-device LLM was too
  weak, and the plain-chat persona replaced it — revisit with Claude
  as a persona prompt)
- On-device LLM (Gemma removed entirely — user decision)
- Barge-in (mic is muted while the avatar speaks)
- iOS / KMP port
- Production key management (API key baked via local.properties is
  POC-only; must move server-side before any distribution)

## Success Criteria (POC — met 2026-07-09)

1. ✅ Voice loop end to end on device: speak → transcript → streamed
   Claude reply → Kokoro voice → lip-synced avatar.
2. ✅ Avatar begins speaking while the LLM/TTS are still producing.
3. ✅ Model/voice/avatar switchable at runtime from the UI.
4. ✅ All heavy assets install once and persist across restarts.
