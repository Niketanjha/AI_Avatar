package com.example.avatar.tts

import android.content.Context
import com.k2fsa.sherpa.onnx.OfflineTts
import com.k2fsa.sherpa.onnx.OfflineTtsConfig
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext

/**
 * Piper (VITS) TTS via sherpa-onnx — the "fast" offline voice. Runs well
 * above real-time on phone CPUs, unlike Kokoro (~2.3x slower than
 * real-time on the test device), at the cost of a flatter voice.
 * Single speaker per model file. Push once with:
 *   adb push device-models/piper/. \
 *     /storage/emulated/0/Android/data/com.example.avatar/files/models/piper/
 *
 * Piper outputs 22.05kHz float samples; resampled to Duix's 16kHz mono.
 */
class PiperTts(private val context: Context) : TtsEngine {

    override val name = "Piper"

    companion object {
        private const val SPEED = 1.0f

        fun modelDir(context: Context): File =
            File(context.getExternalFilesDir("models"), "piper")

        fun isModelPresent(context: Context): Boolean =
            File(modelDir(context), "tokens.txt").exists()
    }

    private var tts: OfflineTts? = null

    override suspend fun load(): Unit = withContext(Dispatchers.IO) {
        val dir = modelDir(context)
        val modelFile = dir.listFiles { f -> f.name.endsWith(".onnx") }?.firstOrNull()
        checkNotNull(modelFile) {
            "Piper model not found at ${dir.absolutePath} — push it via adb first"
        }
        tts = OfflineTts(
            assetManager = null, // load from file paths, not assets
            config = OfflineTtsConfig(
                model = OfflineTtsModelConfig(
                    vits = OfflineTtsVitsModelConfig(
                        model = modelFile.absolutePath,
                        tokens = File(dir, "tokens.txt").absolutePath,
                        dataDir = File(dir, "espeak-ng-data").absolutePath,
                    ),
                    numThreads = 2, // fast anyway; leave cores for Duix render
                ),
            ),
        )
    }

    override val canStream = true

    override fun synthesizeStream(text: String): Flow<ShortArray> = channelFlow {
        val engine = checkNotNull(tts) { "PiperTts.load() not called" }
        val sourceRate = engine.sampleRate()
        val t0 = android.os.SystemClock.elapsedRealtime()

        // Explicit object, NOT a lambda — see KokoroTts (JNI method lookup).
        val callback = object : Function1<FloatArray, Int> {
            var samples16k = 0
            override fun invoke(chunk: FloatArray): Int {
                val pcm = ShortArray(chunk.size) { i ->
                    (chunk[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                }
                val resampled = WavUtil.resampleChunkTo16k(pcm, sourceRate)
                samples16k += resampled.size
                val result = trySendBlocking(resampled)
                return if (result.isSuccess) 1 else 0 // 0 stops generation on cancel
            }
        }

        withContext(Dispatchers.Default) {
            engine.generateWithCallback(text = text, sid = 0, speed = SPEED, callback = callback)
            android.util.Log.i(
                "PipeTiming",
                "synth(piper): done in ${android.os.SystemClock.elapsedRealtime() - t0}ms " +
                    "for ${callback.samples16k / 16}ms of audio (\"${text.take(40)}…\")",
            )
        }
    }.flowOn(Dispatchers.Default)

    override suspend fun synthesizeTo16kWav(text: String, workDir: File, tag: String): File =
        withContext(Dispatchers.Default) {
            val engine = checkNotNull(tts) { "PiperTts.load() not called" }
            val audio = engine.generate(text = text, sid = 0, speed = SPEED)
            val pcm = ShortArray(audio.samples.size) { i ->
                (audio.samples[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
            }
            val out = File(workDir, "tts_piper_16k$tag.wav")
            WavUtil.resamplePcmTo16kWav(pcm, audio.sampleRate, out, minDurationMs = 1100)
            out
        }

    override fun close() {
        tts?.release()
        tts = null
    }
}
