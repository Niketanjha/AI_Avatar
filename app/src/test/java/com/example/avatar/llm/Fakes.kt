package com.example.avatar.llm

import okhttp3.mockwebserver.MockResponse
import org.json.JSONObject

class MemoryAuthStore(var state: AuthState = AuthState()) : AuthStore {
    var writes = 0

    override fun read() = state

    override fun write(state: AuthState) {
        this.state = state
        writes++
    }
}

fun json(vararg pairs: Pair<String, Any?>): MockResponse =
    MockResponse().setHeader("Content-Type", "application/json")
        .setBody(JSONObject(mapOf(*pairs)).toString())

fun apiError(status: Int, code: String, message: String, retryable: Boolean = false): MockResponse =
    json("code" to code, "message" to message, "retryable" to retryable).setResponseCode(status)

fun tokens(access: String, refresh: String, expiresIn: Int = 900): MockResponse =
    json("access_token" to access, "refresh_token" to refresh, "expires_in" to expiresIn)

/** A reply stream exactly as the backend frames it. */
fun sse(vararg events: Pair<String, Map<String, Any?>>): MockResponse =
    MockResponse().setHeader("Content-Type", "text/event-stream").setBody(sseBody(*events))

fun sseBody(vararg events: Pair<String, Map<String, Any?>>): String =
    events.joinToString("") { (name, data) -> "event: $name\ndata: ${JSONObject(data)}\n\n" }

fun meta(conversation: String = "c-1") =
    "meta" to mapOf("conversation_id" to conversation, "persona_id" to "companion")

fun delta(text: String) = "delta" to mapOf("text" to text)

fun sentence(index: Int, text: String) = "sentence" to mapOf("index" to index, "text" to text)

val done = "done" to mapOf("outcome" to "ok", "stop_reason" to "end_turn")
