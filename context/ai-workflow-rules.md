# AI Workflow Rules

## Approach

Build this project incrementally following the build order in
`english_tutor_integration_structure.md` §9. Context files define
what to build, how to build it, and the current state of progress —
implement against these specs, do not infer or invent behavior.
Each pipeline stage must be proven working in isolation before
being wired into the orchestrator.

## Build Order (authoritative)

1. Audio spine: `AudioCapture` + `AudioPlayer` + Silero VAD —
   prove utterance capture and endpointing
2. ASR: Moonshine via sherpa-onnx — log transcripts, no LLM
3. LLM: Gemma via LiteRT-LM — corrections from typed input
4. TTS: Kokoro + phonemizer — play audio via `AudioPlayer`, no avatar
5. Orchestrator (no avatar): full ASR→LLM→TTS loop with
   sentence pipelining
6. Avatar: swap `AudioPlayer` for `DuixAvatar.speak()`
7. Barge-in: parallel VAD monitor + AEC
8. Polish: LoRA fine-tune, model download flow, error/timeout states

Steps 1–5 are independent of the two unverified SDKs (Duix,
LiteRT-LM has partial risk) — do not block early steps on
resolving SDK API questions.

## Scoping Rules

- Work on one build-order step (or a clearly defined slice of one)
  at a time.
- Prefer small, verifiable increments over large speculative changes.
- Do not combine changes across system boundaries (e.g. an adapter
  and the orchestrator) in one step unless the step's definition
  requires it.
- If a change cannot be verified end to end quickly (on device or
  via a testable harness), the scope is too broad — split it.

## Handling Missing Requirements

- Do not invent product behavior not defined in the context files.
- If a requirement is ambiguous, resolve it in the relevant context
  file before implementing.
- If a requirement is missing, add it as an open question in
  `progress-tracker.md` before continuing.
- SDK API uncertainty (Duix, LiteRT-LM): verify against the actual
  installed SDK source before writing adapter calls; record what
  was confirmed in `progress-tracker.md`.

## Protected Files

Do not modify unless explicitly instructed:

- `context/english_tutor_integration_structure.md` — the source
  design document (update the six spec files instead if reality
  diverges, and note the divergence)
- Gradle wrapper files (`gradlew`, `gradle/wrapper/*`)
- Third-party SDK internals (Duix sources under `Duix-Mobile/`)

## Keeping Docs in Sync

Update the relevant context file whenever implementation changes:

- System architecture, boundaries, or interfaces → `architecture.md`
- Code conventions → `code-standards.md`
- Feature scope or success criteria → `project-overview.md`
- UI patterns/tokens → `ui-context.md`
- Always: `progress-tracker.md` after each meaningful change

## Before Moving to the Next Unit

1. The current unit works end to end within its defined scope
   (on device where the unit involves audio or model inference).
2. No invariant defined in `architecture.md` was violated.
3. `progress-tracker.md` reflects the completed work.
4. `./gradlew assembleDebug` passes.
