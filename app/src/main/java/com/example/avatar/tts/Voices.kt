package com.example.avatar.tts

import com.k2fsa.sherpa.onnx.OfflineTtsKittenModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsKokoroModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsMatchaModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsSupertonicModelConfig
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig
import java.io.File

/**
 * One set of sherpa-onnx model files on the phone. Several voices can share
 * a model (Kokoro's speakers, Supertonic's languages). Models are not
 * bundled; push each folder once with:
 *   adb push device-models/<dir>/. \
 *     /storage/emulated/0/Android/data/com.example.avatar/files/models/<dir>/
 */
class VoiceModel(
    /** Engine name for the status line. */
    val name: String,
    /** Folder under the app's `files/models/`. */
    val dir: String,
    /** File whose presence means the model is installed. */
    val marker: String,
    val threads: Int,
    /** Builds the sherpa config from the model folder. */
    val config: (File) -> OfflineTtsModelConfig,
) {
    fun isInstalled(modelsDir: File): Boolean = File(File(modelsDir, dir), marker).exists()
}

/** One row of the Voice dropdown. */
data class Voice(
    /** Saved in preferences, so never reuse or renumber. Kokoro voices use their speaker id. */
    val id: Int,
    val label: String,
    val model: VoiceModel,
    val speakerId: Int = 0,
    val speed: Float = 1f,
    /** True when the voice can read Devanagari text. */
    val hindi: Boolean = false,
    /** Language code for models that take one per call (Supertonic). */
    val lang: String? = null,
    /** Denoising steps for models that take them per call (Supertonic). */
    val steps: Int? = null,
)

object Voices {

    private fun File.path(name: String) = File(this, name).absolutePath

    private fun File.firstOnnx(): String =
        listFiles { f -> f.name.endsWith(".onnx") }?.minByOrNull { it.name }?.absolutePath
            ?: error("No .onnx model in $absolutePath")

    // Multi-lang v1.0 int8. Runs about 2.3x slower than real time on the
    // test phone; 4 threads is the measured best (6 contends with Duix).
    val KOKORO = VoiceModel("Kokoro", "kokoro-multi", "tokens.txt", threads = 4) { dir ->
        // English and Chinese use the lexicons; other languages (incl.
        // Hindi) go through espeak.
        val lexicons = dir.listFiles { f -> f.name.startsWith("lexicon") && f.name.endsWith(".txt") }
            ?.joinToString(",") { it.absolutePath } ?: ""
        OfflineTtsModelConfig(
            kokoro = OfflineTtsKokoroModelConfig(
                model = listOf("model.int8.onnx", "model.onnx").map { File(dir, it) }
                    .firstOrNull { it.exists() }?.absolutePath
                    ?: error("No Kokoro model in ${dir.absolutePath}"),
                voices = dir.path("voices.bin"),
                tokens = dir.path("tokens.txt"),
                dataDir = dir.path("espeak-ng-data"),
                lexicon = lexicons,
                dictDir = File(dir, "dict").takeIf { it.isDirectory }?.absolutePath ?: "",
            ),
        )
    }

    private fun piper(name: String, dir: String) = VoiceModel(name, dir, "tokens.txt", threads = 2) { d ->
        OfflineTtsModelConfig(
            vits = OfflineTtsVitsModelConfig(
                model = d.firstOnnx(),
                tokens = d.path("tokens.txt"),
                dataDir = d.path("espeak-ng-data"),
            ),
        )
    }

    private fun kitten(name: String, dir: String) = VoiceModel(name, dir, "tokens.txt", threads = 2) { d ->
        OfflineTtsModelConfig(
            kitten = OfflineTtsKittenModelConfig(
                model = d.firstOnnx(),
                voices = d.path("voices.bin"),
                tokens = d.path("tokens.txt"),
                dataDir = d.path("espeak-ng-data"),
            ),
        )
    }

    val PIPER = piper("Piper", "piper")
    val PIPER_HI_PRATHAM = piper("Piper Hindi", "piper-hi-pratham")
    val PIPER_HI_PRIYAMVADA = piper("Piper Hindi", "piper-hi-priyamvada")
    val PIPER_HI_ROHAN = piper("Piper Hindi", "piper-hi-rohan")
    val KITTEN_NANO = kitten("Kitten nano", "kitten-nano")
    val KITTEN_MINI = kitten("Kitten mini", "kitten-mini")

    // The vocoder is a separate download; keep it in the same folder.
    val MATCHA = VoiceModel("Matcha", "matcha-en", "tokens.txt", threads = 2) { d ->
        OfflineTtsModelConfig(
            matcha = OfflineTtsMatchaModelConfig(
                acousticModel = d.path("model-steps-3.onnx"),
                vocoder = d.path("vocos-22khz-univ.onnx"),
                tokens = d.path("tokens.txt"),
                dataDir = d.path("espeak-ng-data"),
            ),
        )
    }

    val SUPERTONIC = VoiceModel("Supertonic", "supertonic", "tts.json", threads = 2) { d ->
        OfflineTtsModelConfig(
            supertonic = OfflineTtsSupertonicModelConfig(
                durationPredictor = d.path("duration_predictor.int8.onnx"),
                textEncoder = d.path("text_encoder.int8.onnx"),
                vectorEstimator = d.path("vector_estimator.int8.onnx"),
                vocoder = d.path("vocoder.int8.onnx"),
                ttsJson = d.path("tts.json"),
                unicodeIndexer = d.path("unicode_indexer.bin"),
                voiceStyle = d.path("voice.bin"),
            ),
        )
    }

    private const val KOKORO_SPEED = 0.92f // slightly slower reads as softer

    // Kokoro speaker ids come from kokoro-multi-lang-v1_0 (sherpa-onnx
    // scripts/kokoro/v1.0/generate_voices_bin.py): 0..10 af_, 11..19 am_,
    // 20..23 bf_, 24..27 bm_, 31 hf_alpha, 32 hf_beta.
    private fun kokoro(label: String, sid: Int, hindi: Boolean = false) =
        Voice(sid, label, KOKORO, speakerId = sid, speed = KOKORO_SPEED, hindi = hindi)

    /**
     * Every voice the app knows, in dropdown order. A model's first Hindi
     * voice is the one its English voices hand Devanagari sentences to.
     */
    val ALL: List<Voice> = listOf(
        kokoro("Nicole (soft)", 6),
        kokoro("Bella (warm)", 2),
        kokoro("Heart", 3),
        kokoro("Nova", 7),
        kokoro("Sarah", 9),
        kokoro("Sky", 10),
        kokoro("Emma (British)", 21),
        kokoro("Isabella (British)", 22),
        kokoro("Beta (Hindi)", 32, hindi = true),
        kokoro("Alpha (Hindi)", 31, hindi = true),
        kokoro("Adam (male)", 11),
        kokoro("Michael (male)", 16),
        Voice(-1, "Piper (fast, gapless)", PIPER),
        Voice(-2, "Piper Pratham (Hindi)", PIPER_HI_PRATHAM, hindi = true),
        Voice(-3, "Piper Priyamvada (Hindi)", PIPER_HI_PRIYAMVADA, hindi = true),
        Voice(-4, "Piper Rohan (Hindi)", PIPER_HI_ROHAN, hindi = true),
        Voice(-5, "Matcha (fast)", MATCHA),
        Voice(-6, "Kitten nano (fast)", KITTEN_NANO),
        Voice(-7, "Kitten mini", KITTEN_MINI),
        Voice(-8, "Supertonic", SUPERTONIC, lang = "en", steps = SUPERTONIC_STEPS),
        Voice(-9, "Supertonic (Hindi)", SUPERTONIC, hindi = true, lang = "hi", steps = SUPERTONIC_STEPS),
    )

    private const val SUPERTONIC_STEPS = 5 // the library's default

    fun installed(modelsDir: File): List<Voice> = ALL.filter { it.model.isInstalled(modelsDir) }

    private val devanagari = Regex("[ऀ-ॿ]")

    /**
     * The voice that should read Devanagari sentences while [selected] is
     * the user's pick: itself if it can, else a Hindi voice of the same
     * model, else any installed Hindi voice. Null when there is none.
     */
    fun hindiPartner(selected: Voice, installed: List<Voice>): Voice? =
        selected.takeIf { it.hindi }
            ?: installed.firstOrNull { it.hindi && it.model === selected.model }
            ?: installed.firstOrNull { it.hindi }

    /** Per-sentence voice: Devanagari goes to the Hindi partner, all else to [selected]. */
    fun voiceFor(sentence: String, selected: Voice, installed: List<Voice>): Voice =
        if (devanagari.containsMatchIn(sentence)) hindiPartner(selected, installed) ?: selected
        else selected
}
