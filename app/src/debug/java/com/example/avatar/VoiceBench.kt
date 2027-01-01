package com.example.avatar

import android.content.Context
import android.os.Debug
import android.os.SystemClock
import android.util.Log
import com.example.avatar.text.SentenceChunker
import com.example.avatar.tts.SherpaTts
import com.example.avatar.tts.Voice
import com.example.avatar.tts.Voices
import com.example.avatar.tts.WavUtil
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.consumeAsFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/**
 * Speaks a fixed script through each installed voice along the app's real
 * path (clauses → synthesis queue → one Duix push session per reply), with
 * the avatar on screen, and records when audio became available.
 *
 * Results: files/bench/results.jsonl (one line per spoken sentence, one per
 * model load) and, from the first round, files/bench/<voice>/<n>.wav with
 * the 16kHz audio the avatar was given.
 */
class VoiceBench(private val context: Context, private val vm: PocViewModel) {

    private val outDir = File(context.getExternalFilesDir(null), "bench")
    private val results = File(outDir, "results.jsonl")

    suspend fun run(rounds: Int, only: Set<Int>?) {
        vm.state.first { it == PocState.Ready }
        withContext(Dispatchers.IO) {
            outDir.deleteRecursively()
            outDir.mkdirs()
        }
        val modelsDir = context.getExternalFilesDir("models")!!
        val installed = Voices.installed(modelsDir)
        // One English and one Hindi voice per model, unless told otherwise.
        val voices =
            if (only != null) installed.filter { it.id in only }
            else installed.distinctBy { it.model to it.hindi }
        Log.i(TAG, "start: $rounds rounds, voices=${voices.map { it.label }}")

        for (round in 1..rounds) {
            for (voice in voices) {
                val script = if (voice.hindi) HINDI else ENGLISH + HINGLISH
                val engine = SherpaTts(modelsDir, voice.model)
                try {
                    val heapBefore = Debug.getNativeHeapAllocatedSize()
                    val loadStart = SystemClock.elapsedRealtime()
                    engine.load()
                    record(
                        JSONObject()
                            .put("kind", "load").put("round", round).put("voice", voice.label)
                            .put("load_ms", SystemClock.elapsedRealtime() - loadStart)
                            .put("heap_mb", (Debug.getNativeHeapAllocatedSize() - heapBefore) / 1_048_576.0),
                    )
                    script.forEachIndexed { index, sentence ->
                        speak(engine, voice, round, index, sentence)
                    }
                } catch (e: Exception) {
                    record(
                        JSONObject().put("kind", "error").put("round", round)
                            .put("voice", voice.label).put("error", e.toString()),
                    )
                } finally {
                    engine.close()
                }
            }
        }
        record(JSONObject().put("kind", "done"))
        Log.i(TAG, "DONE")
    }

    /** One scripted reply, spoken the way PocViewModel.runTurn speaks one. */
    private suspend fun speak(engine: SherpaTts, voice: Voice, round: Int, index: Int, sentence: String) =
        coroutineScope {
            val t0 = SystemClock.elapsedRealtime()
            fun ms() = SystemClock.elapsedRealtime() - t0
            val pieces = JSONArray()
            val spoken = ArrayList<ShortArray>()
            val pcmQueue = Channel<ShortArray>(capacity = 8)
            val synthesizer = launch {
                try {
                    for (piece in SentenceChunker.clauses(sentence)) {
                        val start = ms()
                        var first = -1L
                        var chunks = 0
                        var samples = 0
                        engine.stream(piece, voice).collect { pcm ->
                            if (chunks++ == 0) first = ms()
                            samples += pcm.size
                            if (round == 1) spoken += pcm
                            pcmQueue.send(pcm)
                        }
                        pieces.put(
                            JSONObject()
                                .put("words", piece.trim().split(Regex("\\s+")).size)
                                .put("start_ms", start).put("first_chunk_ms", first)
                                .put("done_ms", ms()).put("chunks", chunks)
                                .put("audio_ms", samples / 16),
                        )
                    }
                } finally {
                    pcmQueue.close()
                }
            }
            var firstAudio = -1L
            vm.avatar.value.speakStream(
                pcmQueue.consumeAsFlow().onEach { if (firstAudio < 0) firstAudio = ms() },
            )
            synthesizer.join()
            record(
                JSONObject()
                    .put("kind", "sentence").put("round", round).put("voice", voice.label)
                    .put("voice_id", voice.id).put("hindi", voice.hindi).put("index", index)
                    .put("first_audio_ms", firstAudio).put("playback_done_ms", ms())
                    .put("pieces", pieces),
            )
            if (round == 1) {
                withContext(Dispatchers.IO) {
                    val dir = File(outDir, "voice_${voice.id}".replace('-', 'm')).apply { mkdirs() }
                    val all = ShortArray(spoken.sumOf { it.size })
                    var at = 0
                    for (chunk in spoken) {
                        chunk.copyInto(all, at)
                        at += chunk.size
                    }
                    WavUtil.resamplePcmTo16kWav(all, 16000, File(dir, "${index + 1}.wav"))
                }
            }
        }

    private suspend fun record(line: JSONObject) = withContext(Dispatchers.IO) {
        results.appendText(line.toString() + "\n")
        Log.i(TAG, line.toString().take(300))
    }

    private companion object {
        const val TAG = "TtsBench"

        // Replies the Companion gave in the 2027-01-01 evals.
        val ENGLISH = listOf(
            "I'm doing well, thanks for asking! Just hanging out here, ready to chat.",
            "It's because of how sunlight scatters in the air.",
            "Keep your room cool and dark, and try to go to bed at the same time each night.",
            "Oh, I'm really sorry, that's such a disappointing feeling.",
            "I'm not a real person, I'm an AI companion, but I'm genuinely happy to chat with you.",
            "Octopuses have three hearts, and two of them actually stop beating when they swim.",
        )
        val HINGLISH = listOf(
            "Jaipur toh ghoomne ke liye zabardast jagah hai!",
            "Hawa Mahal aur City Palace bhi must-visit hain, aur Johari Bazaar mein shopping bhi kar lena.",
        )
        val HINDI = listOf(
            "नमस्ते! मैं बिल्कुल ठीक हूं, आपसे बात करके अच्छा लग रहा है।",
            "चाँद पृथ्वी से लगभग तीन लाख चौरासी हज़ार किलोमीटर दूर है।",
            "ये तो काफी थका देने वाला होता है, रात भर जागते रहना।",
            "उफ्फ, इतना सारा काम, थकना तो बनता है।",
        )
    }
}
