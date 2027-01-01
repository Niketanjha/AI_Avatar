# AvatarLLM Brain

## Overview

AvatarLLM Brain is the intelligence backend for the existing AvatarLLM Android
app (the Android project at the repo root, `../`). The app already runs the
full voice loop on-device —
Moonshine ASR + Silero VAD for speech-to-text, Kokoro/Piper for text-to-speech,
Duix for the lip-synced avatar. It used to call Claude **directly** with an API
key baked into the APK (flagged in the app's own docs as "POC-only; must move
server-side before any distribution").

Brain is that server-side move, expanded into a real product backend. The app
now talks only to Brain and holds no model API key. It is a
**text-in → streamed-text-out** service: the app sends the user's transcript
over HTTPS, Brain routes it to the right AI persona, applies guardrails,
maintains conversation and long-term memory, and streams the reply back
token-by-token so the avatar can start speaking within seconds.

## The Persona Concept

A **persona** is a configured agent: its own system prompt, model, guardrail
profile, memory policy, and (optionally) tools. Personas are config-driven and
pluggable — adding one requires a prompt file, a registry row, and a
registration entry, never an architectural change.

### Launch personas

| Persona | ID | Purpose | Guardrail profile |
|---|---|---|---|
| **Counsellor** | `counsellor` | Empathetic supportive conversation. Explicitly *not* a licensed therapist; crisis/self-harm detection with escalation behavior; mandatory audit logging; strictest privacy (never cached, minimal memory). | `strict` |
| **English Tutor** | `english_tutor` | Conversation practice, grammar correction, vocabulary, CEFR-level-adaptive teaching, progress tracking in Postgres. Revives the app's original (parked) product idea with a model that can actually do it. | `standard` |
| **Companion** | `companion` | General friendly conversation and everyday help in English, Hindi (Devanagari) or Hinglish — what the app did when it called Claude directly. The app's default persona. | `standard` |

The user can pick a persona explicitly in the app, or omit it and let the
supervisor router classify the request.

## High-Level Capabilities

- **Streaming chat API** — SSE per turn; text deltas plus sentence-boundary
  events aligned with the app's `SentenceChunker`/TTS pipeline.
- **Multi-agent orchestration** — LangGraph supervisor graph that routes to
  persona agents; per-conversation state via the Postgres checkpointer.
- **Layered guardrails** — rule-based + LLM-based checks on input and output,
  with per-persona profiles and crisis escalation for the Counsellor.
- **Memory** — per-conversation state (LangGraph checkpoints) and
  cross-session user memory (summarized facts/preferences, user-scoped and
  deletable).
- **Caching & cost control** — Anthropic prompt caching for persona prompts,
  Redis response cache for deterministic tutor drills, per-device token
  budgets, model-tier routing.
- **Audit & observability** — append-only audit log for every turn (who, when,
  persona, model, tokens, cost, latency, guardrail verdicts, cache hit),
  structured logging, tracing, health endpoints.
- **Security** — anonymous device registration + backend-issued JWTs, per-device
  rate limiting, no API keys on the client.

## Tech Stack

| Layer | Technology | Role |
|---|---|---|
| API | FastAPI (Python 3.12+, async-first) | HTTP/SSE surface, auth, middleware |
| Orchestration | LangChain + LangGraph | Supervisor + persona agents, checkpointing |
| LLM | Anthropic Claude (Haiku 4.5 / Sonnet 5 / Opus 4.8) | Routing+guardrail tier vs persona tier; configurable per persona |
| Primary store | PostgreSQL | Devices, conversations, messages, personas, audit, memory, tutor progress, LangGraph checkpoints |
| Cache / coordination | Redis | Rate limiting, idempotency, response cache, budget counters |
| Migrations | Alembic | Schema evolution |
| Local/dev deploy | Docker + docker-compose | api + postgres + redis; 12-factor so VPS/Cloud Run later is config-only |

## Scope

### In scope

- The backend service described above, serving the AvatarLLM Android app.
- Three launch personas (Counsellor, English Tutor, Companion) and the machinery to add more.
- Anonymous device-based auth (no user accounts yet).
- Single-node docker-compose deployment; personal use / handful of testers.

### Out of scope

- STT, TTS, avatar rendering — all stay on-device in the app.
- User accounts / third-party auth providers (device identity only for now).
- The mobile-side change that points the app at Brain instead of Anthropic
  (tracked as a Phase 4 hand-off item; implemented in the Android project at
  the repo root, `../app/`).
- Formal compliance regimes (GDPR/HIPAA). Good hygiene is designed in (PII
  redaction, 90-day retention, delete-my-data endpoint planned), but no
  certification target.
- Voice/audio processing of any kind on the backend.

## Success Criteria

1. The app completes a full voice turn (speak → transcript → Brain → streamed
   reply → avatar speech) **with no Anthropic API key on the device**, at
   comparable perceived latency (~first sentence within a few seconds).
2. Both launch personas work end-to-end; explicit selection and auto-routing
   both function.
3. A red-team prompt (injection, self-harm content, PII bait) produces the
   designed guardrail behavior and an audit record — never a raw model reply.
4. Every turn is visible in the audit log with tokens, cost, latency, and
   guardrail verdicts.
5. Adding a test persona #3 requires only a prompt file + config row +
   registration entry.

## Document Map

Read in this order before implementing (see `CLAUDE.md`):

1. `context/architecture.md` — system design, diagrams, data model, API contract
2. `context/project-structure.md` — directory layout
3. `context/ai-workflow-rules.md` — how AI agents must work in this repo
4. `context/implementation-plan.md` — phased roadmap with acceptance criteria
5. `context/progress-tracker.md` — current phase and session notes
