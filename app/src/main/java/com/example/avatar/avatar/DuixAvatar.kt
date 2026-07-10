package com.example.avatar.avatar

import android.content.Context
import ai.guiji.duix.sdk.client.Constant
import ai.guiji.duix.sdk.client.DUIX
import ai.guiji.duix.sdk.client.render.DUIXRenderer
import ai.guiji.duix.sdk.client.render.DUIXTextureView
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.Flow

/**
 * Owns the Duix SDK objects. Every Duix symbol stays inside this file;
 * callers see only attach/prepare/speakWav/interrupt/release.
 *
 * Audio contract (SDK): 16kHz mono 16-bit PCM; playAudio() takes a WAV
 * with a standard 44-byte header; each spoken segment should be >= ~1s
 * (32000 bytes of PCM) or lip-sync won't trigger.
 */
class DuixAvatar(
    private val context: Context,
    private val modelName: String, // avatar model zip URL or cached dir name
) {
    companion object {
        // Duix lip-sync needs >= ~1s per push segment (16kHz mono PCM16)
        private const val MIN_SEGMENT_BYTES = 32000
    }

    private var duix: DUIX? = null
    private var renderer: DUIXRenderer? = null
    private val ready = CompletableDeferred<Unit>()
    private var playbackDone: CompletableDeferred<Unit>? = null

    /** Configure the render surface and start SDK init. Call once. */
    fun attach(view: DUIXTextureView) {
        view.setEGLContextClientVersion(2)
        view.setEGLConfigChooser(8, 8, 8, 8, 16, 0)
        view.isOpaque = false
        val r = DUIXRenderer(context, view)
        view.setRenderer(r)
        view.renderMode = DUIXTextureView.RENDERMODE_WHEN_DIRTY
        renderer = r

        duix = DUIX(context, modelName, r) { event, msg, _ ->
            when (event) {
                Constant.CALLBACK_EVENT_INIT_READY -> ready.complete(Unit)
                Constant.CALLBACK_EVENT_INIT_ERROR ->
                    ready.completeExceptionally(IllegalStateException("Duix init error: $msg"))
                Constant.CALLBACK_EVENT_AUDIO_PLAY_END,
                Constant.CALLBACK_EVENT_AUDIO_PLAY_ERROR ->
                    playbackDone?.complete(Unit)
            }
        }
        duix?.init()
    }

    /** Suspends until the avatar model is loaded and ready to speak. */
    suspend fun prepare() = ready.await()

    /** Plays a 16kHz mono 16-bit WAV with lip-sync; suspends until playback ends. */
    suspend fun speakWav(wavPath: String) {
        val done = CompletableDeferred<Unit>()
        playbackDone = done
        duix?.playAudio(wavPath)
        done.await()
        playbackDone = null
    }

    /**
     * Streams 16kHz mono PCM into Duix while it's being synthesized —
     * lip-synced playback starts on the first chunks instead of waiting
     * for a complete WAV. Pads to Duix's ~1s minimum segment.
     */
    suspend fun speakStream(pcm: Flow<ShortArray>) {
        val done = CompletableDeferred<Unit>()
        playbackDone = done
        val d = duix ?: return
        val t0 = android.os.SystemClock.elapsedRealtime()
        fun ms() = android.os.SystemClock.elapsedRealtime() - t0
        d.startPush()
        var bytesPushed = 0
        var firstChunk = true
        try {
            pcm.collect { frame ->
                if (firstChunk) {
                    android.util.Log.i("PipeTiming", "speakStream: first pcm chunk at +${ms()}ms")
                    firstChunk = false
                }
                val bytes = frame.toLittleEndianBytes()
                // Duix wants small chunks; 3200 bytes = 100ms @16kHz PCM16
                var offset = 0
                while (offset < bytes.size) {
                    val end = minOf(offset + 3200, bytes.size)
                    d.pushPcm(bytes.copyOfRange(offset, end))
                    offset = end
                }
                bytesPushed += bytes.size
            }
            if (bytesPushed in 1 until MIN_SEGMENT_BYTES) {
                d.pushPcm(ByteArray(MIN_SEGMENT_BYTES - bytesPushed)) // silence pad
            }
        } finally {
            d.stopPush()
        }
        val pushDone = ms()
        // 32 bytes per ms of audio @16kHz PCM16
        android.util.Log.i(
            "PipeTiming",
            "speakStream: push finished at +${pushDone}ms, ${bytesPushed}B = ${bytesPushed / 32}ms of audio",
        )
        if (bytesPushed > 0) done.await()
        android.util.Log.i(
            "PipeTiming",
            "speakStream: play.end at +${ms()}ms (waited ${ms() - pushDone}ms after push)",
        )
        playbackDone = null
    }

    private fun ShortArray.toLittleEndianBytes(): ByteArray {
        val out = ByteArray(size * 2)
        for (i in indices) {
            val v = this[i].toInt()
            out[i * 2] = (v and 0xFF).toByte()
            out[i * 2 + 1] = ((v shr 8) and 0xFF).toByte()
        }
        return out
    }

    /**
     * Best-effort emotional gesture: plays a random motion clip if the
     * avatar bundle ships motion regions (many public bundles don't —
     * then this is a harmless no-op). Logged for observability.
     */
    fun gesture() {
        runCatching { duix?.startRandomMotion(true) }
            .onFailure { android.util.Log.w("DuixAvatar", "gesture failed: ${it.message}") }
    }

    /** Stops current playback (barge-in / cancel). */
    fun interrupt() {
        duix?.stopAudio()
        playbackDone?.complete(Unit)
    }

    fun release() {
        duix?.release()
        duix = null
    }
}
