package com.example.avatar.tts

import java.io.File

/**
 * A voice that produces whole WAV files: the platform fallback used when no
 * sherpa voice model is on the phone. Streaming voices are [SherpaTts].
 */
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
}
