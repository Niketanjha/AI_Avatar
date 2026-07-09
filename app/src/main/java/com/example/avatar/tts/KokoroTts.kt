package com.example.avatar.tts

import android.content.Context
import com.k2fsa.sherpa.onnx.OfflineTts
import com.k2fsa.sherpa.onnx.OfflineTtsConfig
import com.k2fsa.sherpa.onnx.OfflineTtsKokoroModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext

/**
 * Kokoro neural TTS via sherpa-onnx — natural voices, fully offline.
 * Model files are not bundled; push once with:
 *   adb push device-models/kokoro-en-v0_19/. \
 *     /storage/emulated/0/Android/data/com.example.avatar/files/models/kokoro/
 *
 * Kokoro outputs 24kHz float samples; we resample to the 16kHz mono
 * 16-bit WAV Duix needs.
 */
class KokoroTts(private val context: Context) : TtsEngine {

    override val name = "Kokoro"

    /**
     * Voice (speaker id) for kokoro-en-v0_19 — switchable at runtime:
     * 0 af, 1 af_bella, 2 af_nicole, 3 af_sarah, 4 af_sky,
     * 5 am_adam, 6 am_michael, 7 bf_emma, 8 bf_isabella,
     * 9 bm_george, 10 bm_lewis.
     */
    @Volatile
    var speakerId: Int = 2 // af_nicole (soft/breathy)

    companion object {
        const val SPEED = 0.92f // slightly slower reads as more sultry

        fun modelDir(context: Context): File =
            File(context.getExternalFilesDir("models"), "kokoro")

        fun isModelPresent(context: Context): Boolean =
            File(modelDir(context), "model.onnx").exists()
    }

    private var tts: OfflineTts? = null

    override suspend fun load(): Unit = withContext(Dispatchers.IO) {
        val dir = modelDir(context)
        check(File(dir, "model.onnx").exists()) {
            "Kokoro model not found at ${dir.absolutePath} — push it via adb first"
        }
        tts = OfflineTts(
            assetManager = null, // load from file paths, not assets
            config = OfflineTtsConfig(
                model = OfflineTtsModelConfig(
                    kokoro = OfflineTtsKokoroModelConfig(
                        model = File(dir, "model.onnx").absolutePath,
                        voices = File(dir, "voices.bin").absolutePath,
                        tokens = File(dir, "tokens.txt").absolutePath,
                        dataDir = File(dir, "espeak-ng-data").absolutePath,
                    ),
                    numThreads = 4,
                ),
            ),
        )
    }

    override val canStream = true

    /**
     * Streams 16kHz PCM chunks as Kokoro generates them — playback can
     * begin ~0.5s into synthesis instead of after it completes.
     */
    override fun synthesizeStream(text: String): Flow<ShortArray> = channelFlow {
        val engine = checkNotNull(tts) { "KokoroTts.load() not called" }
        val sourceRate = engine.sampleRate()

        // Must be an explicit object, NOT a lambda: sherpa's JNI looks up the
        // specialized method `invoke([F)Ljava/lang/Integer;`, which Kotlin 2.x
        // invokedynamic lambdas don't generate (crashes with NoSuchMethodError).
        val callback = object : Function1<FloatArray, Int> {
            override fun invoke(chunk: FloatArray): Int {
                val pcm = ShortArray(chunk.size) { i ->
                    (chunk[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                }
                val result = trySendBlocking(WavUtil.resampleChunkTo16k(pcm, sourceRate))
                return if (result.isSuccess) 1 else 0 // 0 stops generation on cancel
            }
        }

        withContext(Dispatchers.Default) {
            engine.generateWithCallback(
                text = text,
                sid = speakerId,
                speed = SPEED,
                callback = callback,
            )
        }
    }.flowOn(Dispatchers.Default)

    override suspend fun synthesizeTo16kWav(text: String, workDir: File, tag: String): File =
        withContext(Dispatchers.Default) {
            val engine = checkNotNull(tts) { "KokoroTts.load() not called" }
            val audio = engine.generate(text = text, sid = speakerId, speed = SPEED)

            // float [-1,1] @24kHz → PCM16 → 16kHz mono WAV, padded for Duix
            val pcm = ShortArray(audio.samples.size) { i ->
                (audio.samples[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
            }
            val out = File(workDir, "tts_16k$tag.wav")
            WavUtil.resamplePcmTo16kWav(pcm, audio.sampleRate, out, minDurationMs = 1100)
            out
        }

    override fun close() {
        tts?.release()
        tts = null
    }
}
