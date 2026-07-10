package com.example.avatar.asr

import android.content.Context
import com.example.avatar.audio.AudioCapture
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineMoonshineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.OfflineSenseVoiceModelConfig
import com.k2fsa.sherpa.onnx.OfflineWhisperModelConfig
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.transform
import kotlinx.coroutines.withContext

/** Which on-device recognizer drives the mic. */
enum class AsrEngine(val label: String, val dirName: String) {
    MOONSHINE("Moonshine (English, fast)", "moonshine-base"),
    SENSEVOICE("SenseVoice (emotion)", "sensevoice"),
    WHISPER("Whisper (Hindi + multilingual)", "whisper-small"),
}

/** One recognized utterance. Emotion/event only populated by SenseVoice. */
data class Heard(val text: String, val emotion: String?, val event: String?)

/**
 * Silero VAD (bundled asset) + a selectable sherpa-onnx recognizer.
 * Model files are adb-pushed once to files/models/<engine dir>/ —
 * see README "Model setup".
 */
class VoiceRecognizer(private val context: Context) : AutoCloseable {

    companion object {
        private fun modelDir(context: Context, engine: AsrEngine): File =
            File(context.getExternalFilesDir("models"), engine.dirName)

        fun isModelPresent(context: Context, engine: AsrEngine): Boolean =
            File(modelDir(context, engine), "tokens.txt").exists()
    }

    private var vad: Vad? = null
    private var recognizer: OfflineRecognizer? = null

    /** Currently loaded engine, or null before first load. */
    var engine: AsrEngine? = null
        private set

    /**
     * Loads (or switches to) [engine]. VAD is created once; the recognizer
     * is released and rebuilt on every switch. Throws if models are missing.
     */
    suspend fun load(engine: AsrEngine): Unit = withContext(Dispatchers.IO) {
        val dir = modelDir(context, engine)
        check(File(dir, "tokens.txt").exists()) {
            "${engine.label} model not found at ${dir.absolutePath} — push it via adb first"
        }

        if (vad == null) {
            vad = Vad(
                assetManager = context.assets,
                config = VadModelConfig(
                    sileroVadModelConfig = SileroVadModelConfig(
                        model = "models/silero_vad.onnx",
                        threshold = 0.5f,
                        minSilenceDuration = 0.8f, // utterance ends after 800ms silence
                        minSpeechDuration = 0.25f,
                        windowSize = AudioCapture.FRAME_SIZE,
                    ),
                    sampleRate = AudioCapture.SAMPLE_RATE,
                ),
            )
        }

        val modelConfig = when (engine) {
            AsrEngine.MOONSHINE -> OfflineModelConfig(
                moonshine = OfflineMoonshineModelConfig(
                    preprocessor = File(dir, "preprocess.onnx").absolutePath,
                    encoder = File(dir, "encode.int8.onnx").absolutePath,
                    uncachedDecoder = File(dir, "uncached_decode.int8.onnx").absolutePath,
                    cachedDecoder = File(dir, "cached_decode.int8.onnx").absolutePath,
                ),
                tokens = File(dir, "tokens.txt").absolutePath,
                numThreads = 2,
            )
            AsrEngine.SENSEVOICE -> OfflineModelConfig(
                senseVoice = OfflineSenseVoiceModelConfig(
                    model = File(dir, "model.int8.onnx").absolutePath,
                    language = "auto",
                    useInverseTextNormalization = true,
                ),
                tokens = File(dir, "tokens.txt").absolutePath,
                numThreads = 2,
            )
            AsrEngine.WHISPER -> OfflineModelConfig(
                whisper = OfflineWhisperModelConfig(
                    encoder = File(dir, "small-encoder.int8.onnx").absolutePath,
                    decoder = File(dir, "small-decoder.int8.onnx").absolutePath,
                    language = "", // auto-detect (Hindi/English/Hinglish)
                    task = "transcribe",
                ),
                tokens = File(dir, "tokens.txt").absolutePath,
                numThreads = 2,
            )
        }

        recognizer?.release()
        recognizer = OfflineRecognizer(config = OfflineRecognizerConfig(modelConfig = modelConfig))
        this@VoiceRecognizer.engine = engine
    }

    /**
     * Consumes mic frames until the VAD closes one speech segment,
     * then decodes it. Blank text means nothing usable was heard.
     */
    suspend fun listenOnce(frames: Flow<FloatArray>): Heard {
        val v = checkNotNull(vad) { "VoiceRecognizer.load() not called" }
        v.reset()

        val segment = frames
            .transform { frame ->
                v.acceptWaveform(frame)
                while (!v.empty()) {
                    emit(v.front().samples)
                    v.pop()
                }
            }
            .first() // one utterance per call

        return withContext(Dispatchers.Default) { decode(segment) }
    }

    private fun decode(samples: FloatArray): Heard {
        val r = checkNotNull(recognizer)
        val stream = r.createStream()
        return try {
            stream.acceptWaveform(samples, AudioCapture.SAMPLE_RATE)
            r.decode(stream)
            val result = r.getResult(stream)
            Heard(
                text = result.text.trim(),
                emotion = result.emotion.trim().removeSurrounding("<|", "|>")
                    .ifBlank { null },
                event = result.event.trim().removeSurrounding("<|", "|>")
                    .ifBlank { null },
            )
        } finally {
            stream.release()
        }
    }

    override fun close() {
        vad?.release()
        recognizer?.release()
        vad = null
        recognizer = null
    }
}
