package com.example.avatar.asr

import android.content.Context
import com.example.avatar.audio.AudioCapture
import com.k2fsa.sherpa.onnx.OfflineModelConfig
import com.k2fsa.sherpa.onnx.OfflineMoonshineModelConfig
import com.k2fsa.sherpa.onnx.OfflineRecognizer
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig
import com.k2fsa.sherpa.onnx.SileroVadModelConfig
import com.k2fsa.sherpa.onnx.Vad
import com.k2fsa.sherpa.onnx.VadModelConfig
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.transform
import kotlinx.coroutines.withContext

/**
 * Silero VAD (bundled asset) + Moonshine base via sherpa-onnx.
 * Moonshine model files are not bundled; push once with:
 *   adb push device-models/moonshine-base/. \
 *     /storage/emulated/0/Android/data/com.example.avatar/files/models/moonshine-base/
 */
class VoiceRecognizer(private val context: Context) : AutoCloseable {

    companion object {
        fun moonshineDir(context: Context): File =
            File(context.getExternalFilesDir("models"), "moonshine-base")

        fun isModelPresent(context: Context): Boolean =
            File(moonshineDir(context), "tokens.txt").exists()
    }

    private var vad: Vad? = null
    private var recognizer: OfflineRecognizer? = null

    /** Loads VAD + ASR models. Throws if the Moonshine files are missing. */
    suspend fun load() = withContext(Dispatchers.IO) {
        val dir = moonshineDir(context)
        check(File(dir, "tokens.txt").exists()) {
            "ASR model not found at ${dir.absolutePath} — push it via adb first"
        }

        vad = Vad(
            assetManager = context.assets,
            config = VadModelConfig(
                sileroVadModelConfig = SileroVadModelConfig(
                    model = "models/silero_vad.onnx",
                    threshold = 0.5f,
                    minSilenceDuration = 0.8f, // endpointing: utterance ends after 800ms silence
                    minSpeechDuration = 0.25f,
                    windowSize = AudioCapture.FRAME_SIZE,
                ),
                sampleRate = AudioCapture.SAMPLE_RATE,
            ),
        )
        recognizer = OfflineRecognizer(
            config = OfflineRecognizerConfig(
                modelConfig = OfflineModelConfig(
                    moonshine = OfflineMoonshineModelConfig(
                        preprocessor = File(dir, "preprocess.onnx").absolutePath,
                        encoder = File(dir, "encode.int8.onnx").absolutePath,
                        uncachedDecoder = File(dir, "uncached_decode.int8.onnx").absolutePath,
                        cachedDecoder = File(dir, "cached_decode.int8.onnx").absolutePath,
                    ),
                    tokens = File(dir, "tokens.txt").absolutePath,
                    numThreads = 2,
                ),
            ),
        )
    }

    /**
     * Consumes mic frames until the VAD closes one speech segment,
     * then decodes it. Returns the transcript ("" if nothing usable).
     */
    suspend fun listenOnce(frames: Flow<FloatArray>): String {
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

    private fun decode(samples: FloatArray): String {
        val r = checkNotNull(recognizer)
        val stream = r.createStream()
        return try {
            stream.acceptWaveform(samples, AudioCapture.SAMPLE_RATE)
            r.decode(stream)
            r.getResult(stream).text.trim()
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
