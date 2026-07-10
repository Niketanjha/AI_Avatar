package com.example.avatar.llm

import com.anthropic.client.AnthropicClient
import com.anthropic.client.okhttp.AnthropicOkHttpClient
import com.anthropic.models.messages.MessageCreateParams
import com.anthropic.models.messages.MessageParam
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn

/**
 * Cloud LLM: Claude via the Anthropic API, streaming.
 * API key comes from local.properties (anthropicApiKey=...), never source.
 */
class CloudLlm(private val apiKey: String) : TutorLlm {

    /** Claude model id — switchable at runtime from the settings dropdown. */
    @Volatile
    var model: String = "claude-haiku-4-5"

    override val name get() = "Claude"

    private var client: AnthropicClient? = null

    override suspend fun load() {
        check(apiKey.isNotBlank()) { "No Anthropic API key configured" }
        client = AnthropicOkHttpClient.builder()
            .apiKey(apiKey)
            .build()
    }

    override fun generate(
        userText: String,
        history: List<TutorPrompt.Turn>,
        mood: String?,
    ): Flow<String> =
        flow {
            val c = checkNotNull(client) { "CloudLlm.load() not called" }

            val builder = MessageCreateParams.builder()
                .model(model)
                .maxTokens(300L)
                .system(TutorPrompt.SYSTEM)
            history.takeLast(8).forEach { turn ->
                builder.addMessage(
                    MessageParam.builder()
                        .role(MessageParam.Role.USER)
                        .content(turn.student)
                        .build(),
                )
                builder.addMessage(
                    MessageParam.builder()
                        .role(MessageParam.Role.ASSISTANT)
                        .content(turn.tutor)
                        .build(),
                )
            }
            // Mood hint rides on the outgoing message only; history stays clean.
            val outgoing =
                if (mood != null) "$userText\n[the user sounds ${mood.lowercase()}]"
                else userText
            builder.addUserMessage(outgoing)

            c.messages().createStreaming(builder.build()).use { streamResponse ->
                val events = streamResponse.stream().iterator()
                while (events.hasNext()) {
                    val event = events.next()
                    val deltaEvent = event.contentBlockDelta()
                    if (deltaEvent.isPresent) {
                        val text = deltaEvent.get().delta().text()
                        if (text.isPresent) emit(text.get().text())
                    }
                }
            }
        }.flowOn(Dispatchers.IO)

    override fun close() {
        client = null
    }
}
