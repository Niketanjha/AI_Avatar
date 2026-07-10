# Offline English Tutor — Integration Code Structure

**Stack:** Duix Mobile SDK (avatar) · Gemma 3 1B via LiteRT-LM (LLM) · Kokoro (TTS) · Moonshine (ASR) · Silero VAD (turn-taking + barge-in)

**Target:** Android-first (Kotlin + Coroutines/Flow + Jetpack Compose). Notes on iOS parity and KMP boundaries included at the end.

---

## 0. Design principles

1. **Every model sits behind an interface.** The orchestrator never imports an SDK type. This is what lets you swap Moonshine↔Whisper or Kokoro↔Piper without touching pipeline logic — and it quarantines the two SDKs whose exact APIs you must verify (Duix, LiteRT-LM) into a single adapter file each.
2. **Sentence-level pipelining.** Don't wait for the full LLM response before speaking. Chunk the LLM token stream at sentence boundaries, synthesize each sentence as it completes, and start the avatar on sentence 1 while the LLM is still producing sentence 2. This is the single biggest perceived-latency win.
3. **The pipeline is a state machine.** One `TutorOrchestrator` owns state; UI observes it. No business logic in the ViewModel or Activity.
4. **Barge-in is a first-class state transition,** not an afterthought. Mic + VAD stay hot during playback; echo cancellation prevents the avatar's own voice from triggering it.

---

## 1. Package / module layout

```
com.bytechrome.englishtutor/
├── app/                              # UI layer (Compose)
│   ├── MainActivity.kt
│   ├── TutorViewModel.kt
│   └── ui/
│       ├── TutorScreen.kt            # avatar view + captions + mic state
│       └── components/
├── core/
│   ├── audio/
│   │   ├── AudioCapture.kt           # AudioRecord + AEC, emits PCM frames
│   │   ├── AudioPlayer.kt            # AudioTrack, streamed PCM playback
│   │   └── AudioFormat.kt            # 16kHz mono for ASR, 24kHz for Kokoro
│   ├── pipeline/
│   │   ├── TutorOrchestrator.kt      # THE state machine (core of the app)
│   │   ├── TutorState.kt             # sealed state hierarchy
│   │   └── ConversationTurn.kt
│   └── text/
│       └── SentenceChunker.kt        # splits LLM token stream into sentences
├── asr/
│   ├── SpeechRecognizer.kt           # interface
│   ├── moonshine/
│   │   └── MoonshineRecognizer.kt    # via sherpa-onnx (recommended) or moonshine lib
│   └── vad/
│       ├── VoiceActivityDetector.kt  # interface
│       └── SileroVad.kt              # ONNX Runtime, ~2MB
├── llm/
│   ├── LanguageModel.kt              # interface
│   └── gemma/
│       ├── GemmaLlm.kt               # LiteRT-LM wrapper  ⚠ verify API vs SDK
│       └── GrammarPrompt.kt          # system prompt + few-shot templates
├── tts/
│   ├── SpeechSynthesizer.kt          # interface
│   └── kokoro/
│       ├── KokoroTts.kt              # ONNX Runtime inference
│       ├── Phonemizer.kt             # G2P — the tricky on-device bit
│       └── KokoroVoices.kt           # voice-pack enum (af_heart, etc.)
├── avatar/
│   ├── AvatarRenderer.kt             # interface
│   └── duix/
│       └── DuixAvatar.kt             # Duix SDK wrapper  ⚠ verify API vs SDK
└── di/
    └── AppModule.kt                  # Hilt (or Koin) wiring
```

**Native assets** (bundled in `app/src/main/assets/` or downloaded on first run — see §8):
```
assets/models/
├── gemma3-1b-it-int4.litertlm        # ~530 MB
├── moonshine-base/                   # ~58 MB (.ort files + tokenizer)
├── silero_vad.onnx                   # ~2 MB
├── kokoro-int8.onnx                  # ~80 MB
├── kokoro-voices.bin                 # voice embeddings
└── duix/                             # avatar model bundle (from Duix release)
```

---

## 2. Core interfaces

These four files are the contract. Nothing below the orchestrator leaks upward.

```kotlin
// asr/SpeechRecognizer.kt
interface SpeechRecognizer {
    /** Feed 16kHz mono PCM as it arrives; emits partial + final transcripts. */
    fun stream(pcm: Flow<ShortArray>): Flow<Transcript>
    suspend fun reset()
    fun close()
}
data class Transcript(val text: String, val isFinal: Boolean)
```

```kotlin
// llm/LanguageModel.kt
interface LanguageModel {
    /** Streams response tokens for a prompt. Cancellable via coroutine scope. */
    fun generate(prompt: String): Flow<String>   // emits token deltas
    fun close()
}
```

```kotlin
// tts/SpeechSynthesizer.kt
interface SpeechSynthesizer {
    /** Synthesize one sentence → 24kHz mono PCM, streamed in chunks. */
    fun synthesize(text: String, voice: Voice): Flow<ShortArray>
    fun close()
}
```

```kotlin
// avatar/AvatarRenderer.kt
interface AvatarRenderer {
    fun attach(view: View)                 // Duix render surface
    suspend fun prepare()                  // load avatar model
    /** Push PCM for lip-synced playback. Returns when this audio finishes. */
    suspend fun speak(pcm: Flow<ShortArray>)
    fun interrupt()                        // barge-in: stop mid-sentence
    fun close()
}
```

```kotlin
// asr/vad/VoiceActivityDetector.kt
interface VoiceActivityDetector {
    /** true when speech is present in the frame. */
    fun isSpeech(frame: ShortArray): Boolean
    fun reset()
}
```

---

## 3. The orchestrator (state machine)

This is the heart of the app. It owns the conversation loop, sentence-pipelines the LLM→TTS→avatar path, and handles barge-in.

```kotlin
// core/pipeline/TutorState.kt
sealed interface TutorState {
    data object Idle : TutorState
    data object Listening : TutorState                    // mic hot, waiting for speech
    data class Transcribing(val partial: String) : TutorState
    data object Thinking : TutorState                     // LLM generating
    data class Speaking(val caption: String) : TutorState // avatar talking
    data class Error(val message: String) : TutorState
}
```

```kotlin
// core/pipeline/TutorOrchestrator.kt
class TutorOrchestrator(
    private val audioCapture: AudioCapture,
    private val vad: VoiceActivityDetector,
    private val asr: SpeechRecognizer,
    private val llm: LanguageModel,
    private val tts: SpeechSynthesizer,
    private val avatar: AvatarRenderer,
    private val chunker: SentenceChunker,
    private val scope: CoroutineScope,
) {
    private val _state = MutableStateFlow<TutorState>(TutorState.Idle)
    val state: StateFlow<TutorState> = _state.asStateFlow()

    private var speakingJob: Job? = null

    /** Main loop: one call runs the tutor until stop(). */
    fun start() = scope.launch {
        avatar.prepare()
        while (isActive) {
            _state.value = TutorState.Listening
            val utterance = captureUtterance()          // blocks until user finishes
            if (utterance.isBlank()) continue

            _state.value = TutorState.Thinking
            respond(utterance)                          // stream LLM→TTS→avatar
        }
    }

    /**
     * Captures one user turn: opens mic, uses VAD for endpointing,
     * runs ASR on the buffered speech, returns the final transcript.
     */
    private suspend fun captureUtterance(): String {
        val pcm = audioCapture.frames()                 // Flow<ShortArray> @16kHz
            .takeWhile { frame ->
                // endpointing: stop after N ms of trailing silence
                vad.isSpeech(frame) || !silenceTimer.expired()
            }
        var finalText = ""
        asr.stream(pcm).collect { t ->
            if (t.isFinal) finalText = t.text
            else _state.value = TutorState.Transcribing(t.text)
        }
        return finalText
    }

    /**
     * Sentence-pipelined response:
     *   LLM tokens → SentenceChunker → per-sentence TTS → avatar.speak
     * Avatar starts on sentence 1 while LLM still writes sentence 2.
     */
    private suspend fun respond(userText: String) = coroutineScope {
        val prompt = GrammarPrompt.build(userText, history)
        val sentences = Channel<String>(Channel.BUFFERED)

        // Producer: LLM tokens → complete sentences
        val producer = launch {
            chunker.chunk(llm.generate(prompt)).collect { sentence ->
                sentences.send(sentence)
            }
            sentences.close()
        }

        // Consumer: synthesize + speak each sentence in order
        speakingJob = launch {
            for (sentence in sentences) {
                _state.value = TutorState.Speaking(sentence)
                val audio = tts.synthesize(sentence, Voice.AF_HEART)
                avatar.speak(audio)                     // suspends until sentence spoken
                if (bargeInDetected()) { cancel(); break }
            }
        }
        producer.join(); speakingJob?.join()
        history.add(userText, /* full response */)
    }

    /** Barge-in monitor: runs continuously; cancels speaking on user speech. */
    private fun bargeInDetected(): Boolean { /* see §6 */ return false }

    fun stop() { speakingJob?.cancel(); scope.coroutineContext.cancelChildren() }
}
```

---

## 4. Adapter: ASR (Moonshine)

Recommended path: **sherpa-onnx**, which has mature Kotlin/Android bindings, bundles Silero VAD, and supports Moonshine models directly (and was measured dramatically faster than raw whisper.cpp on Android). Moonshine's own C++/Java library is the alternative.

```kotlin
// asr/moonshine/MoonshineRecognizer.kt
class MoonshineRecognizer(context: Context) : SpeechRecognizer {

    private val recognizer = OfflineRecognizer(          // sherpa-onnx
        assetManager = context.assets,
        config = OfflineRecognizerConfig(
            modelConfig = OfflineModelConfig(
                moonshine = OfflineMoonshineModelConfig(
                    preprocessor = "models/moonshine-base/preprocess.onnx",
                    encoder      = "models/moonshine-base/encode.onnx",
                    uncachedDecoder = "models/moonshine-base/uncached_decode.onnx",
                    cachedDecoder   = "models/moonshine-base/cached_decode.onnx",
                ),
                tokens = "models/moonshine-base/tokens.txt",
            ),
        ),
    )

    override fun stream(pcm: Flow<ShortArray>): Flow<Transcript> = flow {
        val s = recognizer.createStream()
        pcm.collect { frame ->
            s.acceptWaveform(frame.toFloat16k(), sampleRate = 16000)
            // Moonshine is non-streaming per-utterance; emit partials via VAD windows
        }
        recognizer.decode(s)
        emit(Transcript(recognizer.getResult(s).text, isFinal = true))
        s.release()
    }.flowOn(Dispatchers.Default)

    override suspend fun reset() { /* recreate stream */ }
    override fun close() = recognizer.release()
}
```

```kotlin
// asr/vad/SileroVad.kt  — also available bundled in sherpa-onnx
class SileroVad(context: Context) : VoiceActivityDetector {
    private val session = OrtEnvironment.getEnvironment()
        .createSession(context.assets.readBytes("models/silero_vad.onnx"))
    // Silero expects 512-sample frames @16kHz; returns speech probability.
    override fun isSpeech(frame: ShortArray): Boolean =
        runInference(frame) > SPEECH_THRESHOLD  // ~0.5
    override fun reset() { /* reset LSTM state h,c */ }
}
```

---

## 5. Adapters: LLM, TTS, Avatar

### 5a. LLM — Gemma 3 1B via LiteRT-LM

⚠ **Verify method names against the LiteRT-LM Android (Kotlin) API you install** — the API surface moved from the older MediaPipe `LlmInference` to LiteRT-LM and continues to evolve. The shape below is representative.

```kotlin
// llm/gemma/GemmaLlm.kt
class GemmaLlm(context: Context) : LanguageModel {

    private val engine = LlmInferenceEngine.create(
        context,
        EngineConfig(
            modelPath = context.assetPath("models/gemma3-1b-it-int4.litertlm"),
            maxTokens = 512,
            preferredBackend = Backend.GPU,   // Android-only option; CPU fallback
            temperature = 0.3f,               // low: grammar correction wants determinism
            topK = 40,
        ),
    )

    override fun generate(prompt: String): Flow<String> = callbackFlow {
        val session = engine.createSession()
        session.addQueryChunk(prompt)
        session.generateResponseAsync { partial, done ->
            trySend(partial)                  // token delta
            if (done) close()
        }
        awaitClose { session.close() }
    }.flowOn(Dispatchers.Default)

    override fun close() = engine.close()
}
```

```kotlin
// llm/gemma/GrammarPrompt.kt
object GrammarPrompt {
    private const val SYSTEM = """
        You are a friendly English tutor. The student is a language learner.
        For each thing they say:
        1. If there are grammar mistakes, gently correct them and show the fixed sentence.
        2. Briefly explain the rule in one sentence.
        3. Ask a natural follow-up question to keep the conversation going.
        Keep replies under 3 sentences. Speak warmly and simply.
    """
    fun build(userText: String, history: History) =
        "$SYSTEM\n${history.render()}\nStudent: $userText\nTutor:"
}
```

> Note: a base 1B model is inconsistent on subtle grammar. Plan to fine-tune (LoRA) on JFLEG / Lang-8 / C4_200M-GEC and convert to `.litertlm`. Keep the prompt above as the zero-shot baseline.

### 5b. TTS — Kokoro (ONNX Runtime)

The hard part on-device isn't the model — it's **phonemization (G2P)**. Kokoro's reference tokenizer (Misaki) depends on Python libs (NLTK/spaCy) that don't run on mobile, so use an on-device G2P: either an espeak-ng-based phonemizer (JNI) or a ported/compiled Misaki. Isolate it in `Phonemizer.kt` so it's swappable.

```kotlin
// tts/kokoro/KokoroTts.kt
class KokoroTts(context: Context, private val phonemizer: Phonemizer) : SpeechSynthesizer {

    private val session = OrtEnvironment.getEnvironment()
        .createSession(context.assets.readBytes("models/kokoro-int8.onnx"))
    private val voices = KokoroVoices.load(context, "models/kokoro-voices.bin")

    override fun synthesize(text: String, voice: Voice): Flow<ShortArray> = flow {
        val phonemes = phonemizer.toPhonemes(text)          // "həˈloʊ ..."
        val tokens = phonemes.toTokenIds()                  // int64, [0] + ids + [0]
        val style = voices[voice]                           // speaker embedding

        val inputs = mapOf(
            "input_ids" to tokens.toTensor(),
            "style"     to style.toTensor(),
            "speed"     to floatArrayOf(1.0f).toTensor(),
        )
        val audio = session.run(inputs)["audio"] as FloatArray  // 24kHz float
        emit(audio.toPcm16())                               // chunk for streaming if long
    }.flowOn(Dispatchers.Default)

    override fun close() = session.close()
}
```

```kotlin
// tts/kokoro/Phonemizer.kt
interface Phonemizer { fun toPhonemes(text: String): String }
// Impl options: EspeakPhonemizer (JNI wrapper over espeak-ng)  ← most reliable
//               MisakiPhonemizer (ported dictionary + G2P fallback)
```

### 5c. Avatar — Duix

⚠ **Verify against the Duix Android SDK.** From the SDK the entry points are `ai.guiji.duix.sdk.client.DUIX`, `DUIXRenderer`/`DUIXTextureView`, `Callback`, and `VirtualModelUtil`; the exact audio-push method names should be confirmed in the SDK source. Keep every Duix symbol inside this one file.

```kotlin
// avatar/duix/DuixAvatar.kt
class DuixAvatar(private val context: Context, private val modelDir: String) : AvatarRenderer {

    private lateinit var duix: DUIX
    private lateinit var renderer: DUIXRenderer
    private val ready = CompletableDeferred<Unit>()

    override fun attach(view: View) {
        val textureView = view as DUIXTextureView
        renderer = DUIXRenderer(context, textureView)
        duix = DUIX(context, modelDir, renderer) { event, msg, info ->
            when (event) {
                Callback.EVENT_INIT_READY -> ready.complete(Unit)
                Callback.EVENT_ERROR      -> { /* surface to state */ }
                // ... playback-finished events used to end speak()
            }
        }
        duix.init()
    }

    override suspend fun prepare() = ready.await()

    override suspend fun speak(pcm: Flow<ShortArray>) {
        // Push PCM frames into Duix's audio input; it drives lip-sync + render.
        // Suspend until Duix signals this audio segment finished.
        duix.startPushAudio()                       // ⚠ confirm exact name
        pcm.collect { frame -> duix.pushAudioFrame(frame) }   // ⚠ confirm
        duix.stopPushAudio()                        // ⚠ confirm
        awaitPlaybackFinished()                     // via Callback event
    }

    override fun interrupt() { duix.stopPushAudio() /* + clear queue */ }
    override fun close() { duix.release() }
}
```

---

## 6. Barge-in + echo cancellation

The two hazards: (1) the avatar's own voice must not be heard as user input, (2) interrupting mid-sentence must be clean.

```kotlin
// core/audio/AudioCapture.kt
class AudioCapture {
    fun frames(): Flow<ShortArray> = flow {
        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,  // enables platform AEC
            16000, CHANNEL_IN_MONO, ENCODING_PCM_16BIT, bufferSize,
        )
        // Explicit AEC/NS in case the source doesn't apply them:
        if (AcousticEchoCanceler.isAvailable())
            AcousticEchoCanceler.create(record.audioSessionId).enabled = true
        if (NoiseSuppressor.isAvailable())
            NoiseSuppressor.create(record.audioSessionId).enabled = true

        record.startRecording()
        val buf = ShortArray(512)
        while (currentCoroutineContext().isActive) {
            val n = record.read(buf, 0, buf.size)
            if (n > 0) emit(buf.copyOf(n))
        }
        record.stop(); record.release()
    }.flowOn(Dispatchers.IO)
}
```

Barge-in logic in the orchestrator: during `Speaking`, run a parallel collector on `audioCapture.frames()` through the VAD. If speech persists for > ~300 ms (debounce so a cough doesn't cut off the tutor), call `avatar.interrupt()`, cancel `speakingJob`, and transition back to `Listening`. AEC on the capture source is what makes this safe while the avatar is audibly speaking.

---

## 7. UI wiring (thin)

```kotlin
// app/TutorViewModel.kt
class TutorViewModel(private val orchestrator: TutorOrchestrator) : ViewModel() {
    val state = orchestrator.state
    fun onStart() = orchestrator.start()
    fun onStop() = orchestrator.stop()
    override fun onCleared() { orchestrator.stop() }
}
```

```kotlin
// app/ui/TutorScreen.kt  (Compose)
@Composable fun TutorScreen(vm: TutorViewModel) {
    val state by vm.state.collectAsStateWithLifecycle()
    Column {
        AndroidView(factory = { DUIXTextureView(it) }) { view ->
            /* orchestrator's DuixAvatar.attach(view) — do once */
        }
        Caption(state)          // partial transcript / tutor caption
        MicIndicator(state)     // Listening / Thinking / Speaking
    }
}
```

---

## 8. Model delivery (important for store limits)

Gemma 3 1B (~530 MB) alone blows past a comfortable APK size. Options:
- **Play Asset Delivery** (install-time or fast-follow) for the big files.
- **Download on first launch** into app storage (show a one-time setup screen); Duix custom avatars are fetched this way anyway (email support@duix.com for the model).
- Bundle only the small ones (Silero, Moonshine, Kokoro) in `assets/`.

Rough on-device footprint: Gemma int4 ~530 MB + Kokoro ~80 MB + Moonshine ~58 MB + Silero ~2 MB + Duix avatar assets ≈ **under 1 GB**.

---

## 9. Suggested build order

1. **Audio spine:** `AudioCapture` + `AudioPlayer` + Silero VAD → prove you can capture an utterance and detect endpoints.
2. **ASR:** wire Moonshine (sherpa-onnx); log transcripts. No LLM yet.
3. **LLM:** Gemma via LiteRT-LM; console-print corrections from typed input.
4. **TTS:** Kokoro + phonemizer; play synthesized audio through `AudioPlayer` (skip avatar).
5. **Orchestrator (no avatar):** full ASR→LLM→TTS loop with sentence pipelining.
6. **Avatar:** swap `AudioPlayer` for `DuixAvatar.speak()`.
7. **Barge-in:** add the parallel VAD monitor + AEC.
8. **Polish:** fine-tuned Gemma LoRA, model download flow, error/timeout states.

Steps 1–5 are entirely independent of the two ⚠-flagged SDKs, so you can build and validate most of the app before pinning down Duix/LiteRT-LM specifics.

---

## 10. iOS parity & KMP boundary

Given your CertifyCorClient KMP work, the natural split:

- **`commonMain` (shared Kotlin):** the interfaces (§2), `TutorState`, `SentenceChunker`, `GrammarPrompt`, and ideally the `TutorOrchestrator` itself — it's pure coroutine logic with no Android types.
- **`androidMain`:** `MoonshineRecognizer`, `GemmaLlm`, `KokoroTts`, `DuixAvatar`, `AudioCapture` — all wrap Android-native runtimes.
- **`iosMain`:** parallel `expect`/`actual` impls — Moonshine (Swift/C++ core), LiteRT-LM iOS Swift API, Kokoro (CoreML, runs on the Neural Engine), Duix iOS SDK, AVAudioEngine for capture with `voiceProcessing` (iOS AEC).

The orchestrator and all pipeline logic stay shared; only the four adapters + audio I/O are platform-specific. That's the whole point of the interface-first design.

## To run a server
cd device-models/duix && python3 -m http.server 800
