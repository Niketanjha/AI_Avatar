package com.example.avatar.llm

import kotlinx.coroutines.flow.Flow

/**
 * One shape for both LLM backends (on-device Gemma, cloud Claude) so the
 * pipeline never cares which is active.
 */
interface TutorLlm : AutoCloseable {
    /** Human-readable backend name for the status line. */
    val name: String

    /** Prepares the backend. Throws if it can't run (missing model/key). */
    suspend fun load()

    /**
     * Streams reply text deltas for one conversation turn.
     * [mood] is an optional detected-emotion hint (e.g. "happy") that
     * shapes tone; it is not stored in history.
     */
    fun generate(
        userText: String,
        history: List<TutorPrompt.Turn>,
        mood: String? = null,
    ): Flow<String>
}
