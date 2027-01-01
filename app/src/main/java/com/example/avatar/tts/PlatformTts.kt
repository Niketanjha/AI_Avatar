package com.example.avatar.tts

import android.content.Context
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.io.File
import java.util.Locale
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * POC stand-in for Kokoro: the platform TextToSpeech engine.
 * Synthesizes to a WAV file, then resamples to the 16kHz mono 16-bit
 * format Duix requires for lip-sync. Fallback when no sherpa voice model is installed.
 */
class PlatformTts(context: Context) : TtsEngine {

    override val name = "Android TTS"

    private val ready = CompletableDeferred<Unit>()
    private val pending = mutableMapOf<String, CompletableDeferred<Unit>>()
    private var counter = 0

    private val tts: TextToSpeech = TextToSpeech(context.applicationContext) { status ->
        if (status == TextToSpeech.SUCCESS) ready.complete(Unit)
        else ready.completeExceptionally(IllegalStateException("TTS init failed ($status)"))
    }.also {
        it.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String) {}
            override fun onDone(utteranceId: String) {
                pending.remove(utteranceId)?.complete(Unit)
            }

            @Deprecated("Deprecated in Java")
            override fun onError(utteranceId: String) {
                pending.remove(utteranceId)
                    ?.completeExceptionally(IllegalStateException("TTS synthesis error"))
            }

            override fun onError(utteranceId: String, errorCode: Int) {
                pending.remove(utteranceId)
                    ?.completeExceptionally(IllegalStateException("TTS synthesis error ($errorCode)"))
            }
        })
    }

    override suspend fun load() {
        ready.await()
        tts.language = Locale.US
    }

    override suspend fun synthesizeTo16kWav(text: String, workDir: File, tag: String): File {
        ready.await()
        tts.language = Locale.US

        val raw = File(workDir, "tts_raw$tag.wav")
        val out = File(workDir, "tts_16k$tag.wav")
        val id = "utt-${counter++}"
        val done = CompletableDeferred<Unit>()
        pending[id] = done

        val result = tts.synthesizeToFile(text, Bundle(), raw, id)
        check(result == TextToSpeech.SUCCESS) { "synthesizeToFile rejected ($result)" }
        done.await()

        withContext(Dispatchers.IO) {
            WavUtil.resampleWavTo16kMono(raw, out, minDurationMs = 1100)
        }
        return out
    }

    override fun close() {
        tts.shutdown()
    }
}
