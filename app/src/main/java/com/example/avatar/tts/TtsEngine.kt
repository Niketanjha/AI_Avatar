package com.example.avatar.tts

import java.io.File
import kotlinx.coroutines.flow.Flow

/** One shape for both TTS backends (Kokoro neural, platform fallback). */
interface TtsEngine : AutoCloseable {
    /** Human-readable engine name for the status line. */
    val name: String

    /** Prepares the engine. Throws if it can't run. */
    suspend fun load()

    /**
     * Synthesizes [text] and returns a 16kHz mono 16-bit WAV ready for
     * DuixAvatar.speakWav(), padded to Duix's ~1s lip-sync minimum.
     * [tag] keeps concurrent pipeline outputs in distinct files.
     */
    suspend fun synthesizeTo16kWav(text: String, workDir: File, tag: String = ""): File

    /** True when [synthesizeStream] is supported. */
    val canStream: Boolean get() = false

    /**
     * Streaming synthesis: emits 16kHz mono PCM chunks while the engine is
     * still generating, so playback can start before synthesis finishes.
     * Only valid when [canStream] is true.
     */
    fun synthesizeStream(text: String): Flow<ShortArray> =
        throw UnsupportedOperationException("$name cannot stream")
}
