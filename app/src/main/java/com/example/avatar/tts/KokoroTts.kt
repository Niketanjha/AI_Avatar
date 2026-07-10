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
 * Uses the multi-lang v1.0 int8 model (English + Hindi + more).
 * Model files are not bundled; push once with:
 *   adb push device-models/kokoro-multi/. \
 *     /storage/emulated/0/Android/data/com.example.avatar/files/models/kokoro-multi/
 *
 * Kokoro outputs 24kHz float samples; we resample to the 16kHz mono
 * 16-bit WAV Duix needs.
 */
class KokoroTts(private val context: Context) : TtsEngine {

    override val name = "Kokoro"

    /** Voice (speaker id), switchable at runtime — see PocViewModel.voices. */
    @Volatile
    var speakerId: Int = DEFAULT_VOICE

    companion object {
        const val SPEED = 0.92f // slightly slower reads as more sultry

        // kokoro-multi-lang-v1_0 speaker ids (authoritative source:
        // sherpa-onnx scripts/kokoro/v1.0/generate_voices_bin.py):
        // 0..10 af_ (alloy aoede bella heart jessica kore nicole nova river
        // sarah sky), 11..19 am_, 20..23 bf_ (alice emma isabella lily),
        // 24..27 bm_, 28 ef_dora, 29 em_alex, 30 ff_siwis,
        // 31 hf_alpha, 32 hf_beta, 33 hm_omega, 34 hm_psi,
        // 35..36 if/im, 37..41 jf/jm, 42..44 pf/pm, 45..52 zf/zm.
        const val DEFAULT_VOICE = 6 // af_nicole (soft/breathy)
        const val HINDI_VOICE = 32 // hf_beta

        fun modelDir(context: Context): File =
            File(context.getExternalFilesDir("models"), "kokoro-multi")

        fun isModelPresent(context: Context): Boolean =
            File(modelDir(context), "tokens.txt").exists()
    }

    private var tts: OfflineTts? = null

    override suspend fun load(): Unit = withContext(Dispatchers.IO) {
        val dir = modelDir(context)
        // int8 packages ship model.int8.onnx; tolerate model.onnx too.
        val modelFile = listOf("model.int8.onnx", "model.onnx")
            .map { File(dir, it) }.firstOrNull { it.exists() }
        checkNotNull(modelFile) {
            "Kokoro model not found at ${dir.absolutePath} — push it via adb first"
        }
        // Multi-lang v1.x needs the lexicons (en/zh) + jieba dict dir in
        // addition to espeak-ng-data; non-listed langs (incl. Hindi) go
        // through espeak G2P.
        val lexicons = dir.listFiles { f -> f.name.startsWith("lexicon") && f.name.endsWith(".txt") }
            ?.joinToString(",") { it.absolutePath } ?: ""
        val dictDir = File(dir, "dict").takeIf { it.isDirectory }?.absolutePath ?: ""

        tts = OfflineTts(
            assetManager = null, // load from file paths, not assets
            config = OfflineTtsConfig(
                model = OfflineTtsModelConfig(
                    kokoro = OfflineTtsKokoroModelConfig(
                        model = modelFile.absolutePath,
                        voices = File(dir, "voices.bin").absolutePath,
                        tokens = File(dir, "tokens.txt").absolutePath,
                        dataDir = File(dir, "espeak-ng-data").absolutePath,
                        lexicon = lexicons,
                        dictDir = dictDir,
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
        val t0 = android.os.SystemClock.elapsedRealtime()

        // Must be an explicit object, NOT a lambda: sherpa's JNI looks up the
        // specialized method `invoke([F)Ljava/lang/Integer;`, which Kotlin 2.x
        // invokedynamic lambdas don't generate (crashes with NoSuchMethodError).
        val callback = object : Function1<FloatArray, Int> {
            var first = true
            var samples16k = 0
            override fun invoke(chunk: FloatArray): Int {
                val pcm = ShortArray(chunk.size) { i ->
                    (chunk[i].coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                }
                val resampled = WavUtil.resampleChunkTo16k(pcm, sourceRate)
                if (first) {
                    first = false
                    android.util.Log.i(
                        "PipeTiming",
                        "synth: first chunk after ${android.os.SystemClock.elapsedRealtime() - t0}ms",
                    )
                }
                samples16k += resampled.size
                val result = trySendBlocking(resampled)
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
            android.util.Log.i(
                "PipeTiming",
                "synth: done in ${android.os.SystemClock.elapsedRealtime() - t0}ms " +
                    "for ${callback.samples16k / 16}ms of audio (\"${text.take(40)}…\")",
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
