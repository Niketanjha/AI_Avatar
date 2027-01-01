package com.example.avatar.llm

import kotlinx.coroutines.flow.Flow

/** What a reply stream carries, in arrival order. */
sealed interface LlmEvent {
    /** Raw reply text as it is generated — caption preview only, never spoken. */
    data class Delta(val text: String) : LlmEvent

    /** One complete sentence, cleared to be spoken. */
    data class Sentence(val text: String) : LlmEvent

    /** The preview shown so far is void; only [Sentence]s received count. */
    data object Retract : LlmEvent
}

/** A failed turn, with a message fit to show the user. */
class LlmException(message: String, cause: Throwable? = null) : Exception(message, cause)

/**
 * The shape the pipeline sees of whatever produces replies, so it never
 * cares what is behind it.
 */
interface TutorLlm : AutoCloseable {
    /** Human-readable backend name for the status line. */
    val name: String

    /** Prepares the backend. Throws [LlmException] if it can't be reached. */
    suspend fun load()

    /**
     * Streams the reply to one user turn. Conversation history is kept by
     * the backend. [mood] is an optional detected-emotion hint (e.g.
     * "happy") that shapes tone. Cancelling the collector cancels the turn.
     * Fails with [LlmException].
     */
    fun generate(userText: String, mood: String? = null): Flow<LlmEvent>
}
