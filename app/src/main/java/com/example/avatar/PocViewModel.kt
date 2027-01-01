package com.example.avatar

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.example.avatar.asr.AsrEngine
import com.example.avatar.asr.VoiceRecognizer
import com.example.avatar.audio.AudioCapture
import com.example.avatar.avatar.DuixAvatar
import com.example.avatar.llm.BrainAuth
import com.example.avatar.llm.BrainLlm
import com.example.avatar.llm.LlmEvent
import com.example.avatar.llm.LlmException
import com.example.avatar.llm.PrefsAuthStore
import com.example.avatar.llm.TutorLlm
import com.example.avatar.setup.ModelSetup
import com.example.avatar.text.SentenceChunker
import com.example.avatar.tts.PlatformTts
import com.example.avatar.tts.SherpaTts
import com.example.avatar.tts.TtsEngine
import com.example.avatar.tts.Voice
import com.example.avatar.tts.VoiceModel
import com.example.avatar.tts.Voices
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.consumeAsFlow
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

sealed interface PocState {
    data class SettingUp(val label: String, val percent: Int) : PocState
    data object AvatarLoading : PocState
    data object Ready : PocState
    data object Listening : PocState
    data object Thinking : PocState
    data object Speaking : PocState
    data class Error(val message: String) : PocState
}

class PocViewModel(app: Application) : AndroidViewModel(app) {

    // ---- Settings (persisted; dropdowns in the UI) ----

    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)

    private val modelsDir: File = app.getExternalFilesDir("models")!!

    // Voices whose model files are on the phone (display name to id).
    private val installedVoices = Voices.installed(modelsDir)
    val voices = installedVoices.map { it.label to it.id }
    val asrEngines = AsrEngine.entries.map { it.label to it.name }
    val avatars = listOf(
        "Lily" to "${BuildConfig.MODEL_BASE_URL}/Lily.zip",
        "Bendi" to "${BuildConfig.MODEL_BASE_URL}/bendi3_20240518.zip",
    )

    /**
     * Personas the backend offers (display name to id). Starts from the list
     * seen last time, so the dropdown works before the backend has answered.
     */
    private val _personas = MutableStateFlow(cachedPersonas())
    val personas: StateFlow<List<Pair<String, String>>> = _personas.asStateFlow()

    private val _persona =
        MutableStateFlow(prefs.getString("persona", BrainLlm.DEFAULT_PERSONA)!!)
    val persona: StateFlow<String> = _persona.asStateFlow()

    private val _voice = MutableStateFlow(
        (installedVoices.firstOrNull()?.id ?: 0).let { first ->
            prefs.getInt("voice", first).takeIf { saved -> installedVoices.any { it.id == saved } } ?: first
        },
    )
    val voice: StateFlow<Int> = _voice.asStateFlow()

    private val _asrEngine = MutableStateFlow(
        runCatching { AsrEngine.valueOf(prefs.getString("asrEngine", AsrEngine.MOONSHINE.name)!!) }
            .getOrDefault(AsrEngine.MOONSHINE),
    )
    val asrEngine: StateFlow<AsrEngine> = _asrEngine.asStateFlow()

    /** Detected user emotion for the last utterance (SenseVoice only). */
    private val _mood = MutableStateFlow<String?>(null)
    val mood: StateFlow<String?> = _mood.asStateFlow()

    private val _avatarUrl =
        MutableStateFlow(prefs.getString("avatarUrl", avatars.first().second)!!)
    val avatarUrl: StateFlow<String> = _avatarUrl.asStateFlow()

    // ---- Pipeline pieces ----

    private val _state = MutableStateFlow<PocState>(PocState.SettingUp("Checking models", 0))
    val state: StateFlow<PocState> = _state.asStateFlow()

    private val _avatar = MutableStateFlow(DuixAvatar(app, _avatarUrl.value))
    val avatar: StateFlow<DuixAvatar> = _avatar.asStateFlow()

    // Replies come from the backend; the app holds no model API key.
    private val brain = BrainLlm.httpClient().let { http ->
        BrainLlm(
            baseUrl = BuildConfig.BRAIN_BASE_URL,
            auth = BrainAuth(
                BuildConfig.BRAIN_BASE_URL,
                http,
                PrefsAuthStore(app),
                BuildConfig.VERSION_NAME,
            ),
            client = http,
            appVersion = BuildConfig.VERSION_NAME,
        )
    }
    private val llm: TutorLlm = brain

    // Only the selected voice's model and its Hindi partner's are kept in
    // memory. The lock covers loading and every turn's synthesis, so a
    // model is never released while it is speaking.
    private val engines = mutableMapOf<VoiceModel, SherpaTts>()
    private val voiceLock = Mutex()

    // Android's own voice, used only when no voice model is on the phone.
    private val platformTts: TtsEngine? =
        if (installedVoices.isEmpty()) PlatformTts(app) else null

    private fun selectedVoice(): Voice? = installedVoices.firstOrNull { it.id == _voice.value }
    private val audioCapture = AudioCapture()
    private val asr = VoiceRecognizer(app)
    private var conversationJob: Job? = null

    /** True once avatar model files exist locally; gates rendering the avatar view. */
    private val _modelsReady = MutableStateFlow(ModelSetup.isReady(app, _avatarUrl.value))
    val modelsReady: StateFlow<Boolean> = _modelsReady.asStateFlow()

    /** Backend connection state, or the reason the last attempt failed. */
    private val _llmStatus = MutableStateFlow("Backend: connecting…")
    val llmStatus: StateFlow<String> = _llmStatus.asStateFlow()

    /** Streaming tutor reply shown as caption. */
    private val _reply = MutableStateFlow("")
    val reply: StateFlow<String> = _reply.asStateFlow()

    /** Last transcript of the user's speech. */
    private val _transcript = MutableStateFlow("")
    val transcript: StateFlow<String> = _transcript.asStateFlow()

    private val _asrStatus = MutableStateFlow("ASR: loading…")
    val asrStatus: StateFlow<String> = _asrStatus.asStateFlow()

    private val _ttsStatus = MutableStateFlow("Voice: loading…")
    val ttsStatus: StateFlow<String> = _ttsStatus.asStateFlow()
    private val _asrReady = MutableStateFlow(false)
    val asrReady: StateFlow<Boolean> = _asrReady.asStateFlow()

    /** True while the hands-free conversation loop is running. */
    private val _conversationOn = MutableStateFlow(false)
    val conversationOn: StateFlow<Boolean> = _conversationOn.asStateFlow()

    init {
        brain.personaId = _persona.value

        viewModelScope.launch {
            try {
                if (!_modelsReady.value) {
                    ModelSetup.ensureModels(getApplication(), _avatarUrl.value) { p ->
                        _state.value = PocState.SettingUp(p.label, p.percent)
                    }
                    _modelsReady.value = true
                }
                _state.value = PocState.AvatarLoading
                _avatar.value.prepare()
                _state.value = PocState.Ready
            } catch (e: Exception) {
                _state.value = PocState.Error(e.message ?: "Setup failed")
            }
        }
        viewModelScope.launch { connectBackend() }
        viewModelScope.launch { loadVoice() }
        viewModelScope.launch { loadAsr(_asrEngine.value) }
    }

    /**
     * Signs in, opens the connection and refreshes the persona list. The
     * backend may be started after the app, so a failure here is only
     * reported: every later attempt (and every turn) tries again.
     */
    private suspend fun connectBackend() {
        try {
            llm.load()
            val offered = brain.personas().map { it.displayName to it.id }
            if (offered.isNotEmpty()) {
                _personas.value = offered
                prefs.edit().putString("personas", encodePersonas(offered)).apply()
                if (offered.none { it.second == _persona.value }) {
                    selectPersona(
                        offered.firstOrNull { it.second == BrainLlm.DEFAULT_PERSONA }?.second
                            ?: offered.first().second,
                    )
                }
            }
            _llmStatus.value = backendReadyStatus()
        } catch (e: LlmException) {
            _llmStatus.value = "Backend: ${e.message}"
        }
    }

    private fun backendReadyStatus(): String {
        val name = _personas.value.firstOrNull { it.second == _persona.value }?.first
        return "Backend: ${name ?: _persona.value}"
    }

    private fun cachedPersonas(): List<Pair<String, String>> =
        runCatching {
            val saved = JSONArray(prefs.getString("personas", "[]"))
            List(saved.length()) { i ->
                saved.getJSONObject(i).let { it.getString("name") to it.getString("id") }
            }
        }.getOrDefault(emptyList())
            .ifEmpty { listOf("Companion" to BrainLlm.DEFAULT_PERSONA) }

    private fun encodePersonas(personas: List<Pair<String, String>>): String =
        JSONArray(personas.map { (name, id) -> JSONObject().put("name", name).put("id", id) })
            .toString()

    private suspend fun loadAsr(engine: AsrEngine) {
        if (!VoiceRecognizer.isModelPresent(getApplication(), engine)) {
            _asrStatus.value = "ASR: ${engine.label} model missing — adb push it first"
            _asrReady.value = false
            return
        }
        try {
            _asrStatus.value = "ASR: loading ${engine.label}…"
            _asrReady.value = false
            asr.load(engine)
            _asrStatus.value = "ASR: ${engine.label}"
            _asrReady.value = true
        } catch (e: Exception) {
            _asrStatus.value = "ASR: ${e.message}"
        }
    }

    // ---- Settings selection ----

    /** Switching persona starts a new conversation with the backend. */
    fun selectPersona(personaId: String) {
        _persona.value = personaId
        prefs.edit().putString("persona", personaId).apply()
        brain.personaId = personaId
        _llmStatus.value = backendReadyStatus()
    }

    fun selectVoice(voiceId: Int) {
        if (voiceId == _voice.value) return
        _voice.value = voiceId
        prefs.edit().putInt("voice", voiceId).apply()
        viewModelScope.launch { loadVoice() }
    }

    /**
     * Loads the models the selected voice needs and releases the rest. A
     * failure shows in the status line; the turn that needs the voice
     * reports it again.
     */
    private suspend fun loadVoice() = voiceLock.withLock {
        _ttsStatus.value = "Voice: loading…"
        try {
            val selected = selectedVoice()
            if (selected == null) {
                platformTts?.load()
                _ttsStatus.value = "Voice: ${platformTts?.name}"
                return@withLock
            }
            val needed = listOfNotNull(
                selected.model,
                Voices.hindiPartner(selected, installedVoices)?.model,
            ).distinct()
            (engines.keys - needed.toSet()).forEach { engines.remove(it)?.close() }
            for (model in needed) {
                if (model in engines) continue
                engines[model] = SherpaTts(modelsDir, model).also { it.load() }
            }
            _ttsStatus.value = "Voice: ${needed.map { it.name }.distinct().joinToString(" + ")}"
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _ttsStatus.value = "Voice: ${e.message}"
        }
    }

    fun selectAsrEngine(engineName: String) {
        val engine = runCatching { AsrEngine.valueOf(engineName) }.getOrNull() ?: return
        if (engine == _asrEngine.value || _state.value != PocState.Ready) return
        _asrEngine.value = engine
        prefs.edit().putString("asrEngine", engine.name).apply()
        viewModelScope.launch { loadAsr(engine) }
    }

    /**
     * Swaps the Duix avatar: downloads the bundle if missing (local server),
     * releases the old DUIX instance, and emits a new one — the UI recreates
     * the render view (Duix render surfaces are single-use) and re-attaches.
     */
    fun selectAvatar(url: String) {
        if (url == _avatarUrl.value || _state.value != PocState.Ready) return
        _avatarUrl.value = url
        prefs.edit().putString("avatarUrl", url).apply()
        viewModelScope.launch {
            try {
                ModelSetup.ensureModels(getApplication(), url) { p ->
                    _state.value = PocState.SettingUp(p.label, p.percent)
                }
                _state.value = PocState.AvatarLoading
                _avatar.value.release()
                _avatar.value = DuixAvatar(getApplication(), url) // UI re-attaches
                _avatar.value.prepare()
                _state.value = PocState.Ready
            } catch (e: Exception) {
                _state.value = PocState.Error(e.message ?: "Avatar switch failed")
            }
        }
    }

    /**
     * Phase 4: hands-free loop — listen, transcribe, respond, speak, repeat.
     * Mic is only consumed while Listening (no barge-in in the POC).
     * Caller must hold RECORD_AUDIO permission.
     */
    fun startConversation() {
        if (_conversationOn.value || !_asrReady.value) return
        if (_state.value != PocState.Ready) return
        _conversationOn.value = true
        conversationJob = viewModelScope.launch {
            // While the user is still speaking: sign in and open the
            // connection, so the first turn does not wait on either.
            launch { connectBackend() }
            try {
                while (isActive) {
                    _state.value = PocState.Listening
                    _transcript.value = ""
                    _mood.value = null
                    launch {
                        // Renew a token that is about to expire now, not
                        // inside the turn. A failure is reported by the turn.
                        try {
                            brain.keepSignedIn()
                        } catch (_: LlmException) {
                        }
                    }
                    val heard = asr.listenOnce(audioCapture.frames())
                    if (heard.text.isBlank()) continue
                    _transcript.value = heard.text
                    _mood.value = heard.emotion
                        ?.takeIf { !it.equals("NEUTRAL", ignoreCase = true) }
                    runTurn(heard.text, _mood.value)
                }
            } catch (e: CancellationException) {
                throw e // normal stop — never report cancellation as an error
            } catch (e: LlmException) {
                // The backend can come back: stop talking, stay usable.
                _llmStatus.value = "Backend: ${e.message}"
                _conversationOn.value = false
                _state.value = PocState.Ready
            } catch (e: Exception) {
                _state.value = PocState.Error(e.message ?: "Conversation failed")
                _conversationOn.value = false
            }
        }
    }

    fun stopConversation() {
        conversationJob?.cancel()
        conversationJob = null
        _conversationOn.value = false
        _avatar.value.interrupt()
        _state.value = PocState.Ready
    }

    /** Phase 1 checkpoint: avatar speaks a bundled 16k mono WAV. */
    fun speakTest() {
        if (_state.value != PocState.Ready) return
        viewModelScope.launch {
            _state.value = PocState.Speaking
            try {
                val wav = withContext(Dispatchers.IO) { copyAssetWav() }
                _avatar.value.speakWav(wav.absolutePath)
            } catch (e: Exception) {
                _state.value = PocState.Error(e.message ?: "Playback failed")
                return@launch
            }
            _state.value = PocState.Ready
        }
    }

    /** Phases 2+3: typed text → LLM reply → TTS → avatar speaks it. */
    fun sendText(userText: String) {
        val text = userText.trim()
        if (text.isEmpty() || _state.value != PocState.Ready) return
        viewModelScope.launch {
            try {
                runTurn(text)
                _state.value = PocState.Ready
            } catch (e: CancellationException) {
                throw e
            } catch (e: LlmException) {
                _llmStatus.value = "Backend: ${e.message}"
                _state.value = PocState.Ready
            } catch (e: Exception) {
                _state.value = PocState.Error(e.message ?: "Turn failed")
            }
        }
    }

    /**
     * One turn, sentence-pipelined: the avatar starts speaking sentence 1
     * while the LLM is still generating sentence 2 and TTS pre-synthesizes
     * the next sentence during playback. Only sentences the backend has
     * cleared are spoken. If the backend fails part-way, what was cleared
     * is still spoken before the failure is thrown.
     */
    private suspend fun runTurn(text: String, mood: String? = null) = coroutineScope {
        _state.value = PocState.Thinking
        _reply.value = ""
        if (mood != null) _avatar.value.gesture() // best-effort emotional motion

        val sentences = Channel<String>(Channel.BUFFERED)
        var failure: LlmException? = null
        val producer = launch {
            // Caption: a live preview of the text as it is generated, giving
            // way to the cleared sentences once a reply has had text withheld
            // and when the reply is complete.
            var preview: String? = ""
            val cleared = StringBuilder()
            try {
                llm.generate(text, mood).collect { event ->
                    when (event) {
                        is LlmEvent.Delta -> preview = preview?.plus(event.text)
                        is LlmEvent.Sentence -> {
                            if (cleared.isNotEmpty()) cleared.append(' ')
                            cleared.append(event.text)
                            sentences.send(event.text)
                        }
                        LlmEvent.Retract -> preview = null
                    }
                    _reply.value =
                        preview?.takeIf { it.length > cleared.length } ?: cleared.toString()
                }
                _reply.value = cleared.toString()
            } catch (e: LlmException) {
                failure = e
            } finally {
                sentences.close()
            }
        }

        val selected = selectedVoice()
        if (selected != null) voiceLock.withLock {
            // Streaming path. Some voices (Kokoro) deliver no audio until a
            // whole text unit is synthesized and run slower than real-time
            // on this hardware, so: (1) synthesize clause-sized units, not
            // whole sentences; (2) synthesize ahead into a queue while
            // earlier audio plays; (3) push everything into ONE continuous
            // Duix session per reply — no per-sentence play.end waits.
            val turnStart = android.os.SystemClock.elapsedRealtime()
            fun ms() = android.os.SystemClock.elapsedRealtime() - turnStart
            val pcmQueue = Channel<ShortArray>(capacity = 8)
            val synthesizer = launch {
                try {
                    for (sentence in sentences) {
                        val speakable = stripUnspeakable(sentence)
                        if (speakable.isBlank()) continue
                        // Hindi sentences go to a Hindi voice.
                        val voice = Voices.voiceFor(speakable, selected, installedVoices)
                        val engine = checkNotNull(engines[voice.model]) {
                            "${voice.model.name} voice is not loaded"
                        }
                        for (piece in SentenceChunker.clauses(speakable)) {
                            android.util.Log.i(
                                "PipeTiming",
                                "turn: synth start +${ms()}ms (\"${piece.take(40)}…\")",
                            )
                            engine.stream(piece, voice).collect { pcmQueue.send(it) }
                        }
                    }
                } finally {
                    pcmQueue.close()
                }
            }
            var audioStarted = false
            _avatar.value.speakStream(
                pcmQueue.consumeAsFlow().onEach {
                    if (!audioStarted) {
                        audioStarted = true
                        _state.value = PocState.Speaking
                        android.util.Log.i("PipeTiming", "turn: first audio +${ms()}ms")
                    }
                },
            )
            android.util.Log.i("PipeTiming", "turn: playback done +${ms()}ms")
            synthesizer.join()
        } else {
            // WAV path (platform TTS): synthesize one sentence ahead.
            val engine = checkNotNull(platformTts)
            val wavs = Channel<File>(capacity = 1)
            val synthesizer = launch {
                try {
                    var i = 0
                    for (sentence in sentences) {
                        val speakable = stripUnspeakable(sentence)
                        if (speakable.isBlank()) continue
                        wavs.send(engine.synthesizeTo16kWav(speakable, workDir(), tag = "_${i++ % 4}"))
                    }
                } finally {
                    wavs.close()
                }
            }
            for (wav in wavs) {
                _state.value = PocState.Speaking
                _avatar.value.speakWav(wav.absolutePath)
            }
            synthesizer.join()
        }
        producer.join()

        failure?.let { throw it }
        _llmStatus.value = backendReadyStatus()
    }

    /** Drop emojis/symbols the TTS would read aloud awkwardly. */
    private fun stripUnspeakable(text: String): String =
        text.replace(Regex("[\\p{So}\\p{Sk}\\p{Cs}\\p{Co}]+"), " ").trim()

    private fun workDir(): File = getApplication<Application>().cacheDir

    private fun copyAssetWav(): File {
        val app = getApplication<Application>()
        val out = File(app.cacheDir, "test.wav")
        if (!out.exists()) {
            app.assets.open("wav/test.wav").use { input ->
                out.outputStream().use { input.copyTo(it) }
            }
        }
        return out
    }

    override fun onCleared() {
        conversationJob?.cancel()
        _avatar.value.release()
        llm.close()
        engines.values.forEach { it.close() }
        platformTts?.close()
        asr.close()
    }
}
