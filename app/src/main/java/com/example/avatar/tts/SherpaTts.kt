package com.example.avatar.tts

import android.os.SystemClock
import android.util.Log
import com.k2fsa.sherpa.onnx.GenerationConfig
import com.k2fsa.sherpa.onnx.OfflineTts
import com.k2fsa.sherpa.onnx.OfflineTtsConfig
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext

/**
 * One loaded sherpa-onnx voice model (see [Voices]), fully offline. Its
 * audio is resampled to the 16kHz mono PCM Duix needs.
 */
class SherpaTts(private val modelsDir: File, val model: VoiceModel) : AutoCloseable {

    private var tts: OfflineTts? = null

    /** Loads the model. Throws if its files are missing or unusable. */
    suspend fun load(): Unit = withContext(Dispatchers.IO) {
        val dir = File(modelsDir, model.dir)
        check(model.isInstalled(modelsDir)) {
            "${model.name} model not found at ${dir.absolutePath} — push it via adb first"
        }
        val config = model.config(dir).apply { numThreads = model.threads }
        tts = OfflineTts(
            assetManager = null, // load from file paths, not assets
            config = OfflineTtsConfig(model = config),
        )
    }

    /**
     * Synthesizes [text] in [voice], emitting 16kHz PCM as the engine hands
     * it over. Some engines (Kokoro) deliver a whole text unit in one burst
     * at the end, so callers should pass clause-sized units.
     */
    fun stream(text: String, voice: Voice): Flow<ShortArray> = channelFlow {
        val engine = checkNotNull(tts) { "${model.name} voice is not loaded" }
        val sourceRate = engine.sampleRate()
        val t0 = SystemClock.elapsedRealtime()

        // Must be an explicit object, NOT a lambda: sherpa's JNI looks up the
        // specialized method `invoke([F)Ljava/lang/Integer;`, which Kotlin 2.x
        // invokedynamic lambdas don't generate (crashes with NoSuchMethodError).
        val callback = object : Function1<FloatArray, Int> {
            var chunks = 0
            var samples16k = 0
            override fun invoke(chunk: FloatArray): Int {
                val pcm = ShortArray(chunk.size) { i ->
                    (chunk[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                }
                val resampled = WavUtil.resampleChunkTo16k(pcm, sourceRate)
                if (chunks++ == 0) {
                    Log.i(TAG, "synth(${model.name}): first chunk after ${SystemClock.elapsedRealtime() - t0}ms")
                }
                samples16k += resampled.size
                val result = trySendBlocking(resampled)
                return if (result.isSuccess) 1 else 0 // 0 stops generation on cancel
            }
        }

        withContext(Dispatchers.Default) {
            if (voice.lang == null && voice.steps == null) {
                engine.generateWithCallback(
                    text = text,
                    sid = voice.speakerId,
                    speed = voice.speed,
                    callback = callback,
                )
            } else {
                engine.generateWithConfigAndCallback(
                    text = text,
                    config = GenerationConfig(
                        speed = voice.speed,
                        sid = voice.speakerId,
                        extra = voice.lang?.let { mapOf("lang" to it) },
                    ).apply { voice.steps?.let { numSteps = it } },
                    callback = callback,
                )
            }
            Log.i(
                TAG,
                "synth(${model.name}): done in ${SystemClock.elapsedRealtime() - t0}ms " +
                    "for ${callback.samples16k / 16}ms of audio in ${callback.chunks} chunks " +
                    "(\"${text.take(40)}…\")",
            )
        }
    }.flowOn(Dispatchers.Default)

    override fun close() {
        tts?.release()
        tts = null
    }

    private companion object {
        const val TAG = "PipeTiming"
    }
}
