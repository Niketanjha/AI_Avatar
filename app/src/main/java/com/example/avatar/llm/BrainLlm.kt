package com.example.avatar.llm

import java.io.IOException
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Call
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import org.json.JSONException
import org.json.JSONObject

/** A personality the backend offers (`GET /v1/personas`). */
data class Persona(val id: String, val displayName: String)

/**
 * Replies come from the AvatarLLM backend (`backend/` in this repo), which
 * owns the model, the prompts, the safety checks and the conversation
 * history. The app holds no model API key. This file is the only one that
 * knows the chat protocol: `POST /v1/chat`, answered as a server-sent event
 * stream (`meta`, `delta`, `sentence`, `guardrail`, `done`, `error`).
 */
class BrainLlm(
    private val baseUrl: String,
    private val auth: BrainAuth,
    private val client: OkHttpClient,
    private val appVersion: String,
    private val retryDelayMs: Long = 300,
) : TutorLlm {

    /** Which persona answers. Changing it starts a new conversation. */
    @Volatile
    var personaId: String = DEFAULT_PERSONA
        set(value) {
            if (value != field) conversationId = null
            field = value
        }

    /** The backend's id for this app session's conversation; null until the first turn. */
    @Volatile
    private var conversationId: String? = null

    override val name get() = "Backend"

    override suspend fun load() = warm()

    /**
     * Gets everything a turn needs ready ahead of it: a token that is not
     * about to expire, and an open connection to the backend.
     */
    suspend fun warm() = reaching {
        auth.accessToken()
        client.newCall(Request.Builder().url("$baseUrl/healthz").build()).await().close()
    }

    /** Renews the access token if it is close to expiry; no network otherwise. */
    suspend fun keepSignedIn() = reaching { auth.accessToken() }

    suspend fun personas(): List<Persona> = reaching {
        var token = auth.accessToken()
        var response = getPersonas(token)
        if (response.code == 401) {
            response.close()
            auth.invalidate(token)
            token = auth.accessToken()
            response = getPersonas(token)
        }
        response.use {
            if (!it.isSuccessful) throw LlmException(it.toApiError().message)
            val list = JSONObject(it.body?.string().orEmpty()).getJSONArray("personas")
            List(list.length()) { i ->
                val item = list.getJSONObject(i)
                Persona(item.getString("id"), item.getString("display_name"))
            }
        }
    }

    private suspend fun getPersonas(token: String): Response =
        client.newCall(
            Request.Builder().url("$baseUrl/v1/personas")
                .header("Authorization", "Bearer $token").build(),
        ).await()

    override fun generate(userText: String, mood: String?): Flow<LlmEvent> = channelFlow {
        val inFlight = AtomicReference<Call?>()
        launch(Dispatchers.IO) {
            try {
                Turn(userText, mood, inFlight) { send(it) }.run()
                close()
            } catch (e: CancellationException) {
                throw e
            } catch (e: LlmException) {
                close(e)
            } catch (e: IOException) {
                close(unreachable(e))
            } catch (e: JSONException) {
                close(unreadable(e))
            }
        }
        // Runs when the collector stops listening too: dropping the
        // connection is what tells the backend to stop the turn.
        awaitClose { inFlight.get()?.cancel() }
    }

    /** One user turn: a single turn id across every attempt made for it. */
    private inner class Turn(
        private val userText: String,
        private val mood: String?,
        private val inFlight: AtomicReference<Call?>,
        private val emit: suspend (LlmEvent) -> Unit,
    ) {
        // The backend de-duplicates on this: re-sending the same id can never
        // produce a second reply to the same utterance.
        private val turnId = UUID.randomUUID().toString()
        private var retried = false
        private var reauthorized = false
        private var startedOver = false
        private var inFlightWaits = 0
        private var sentences = 0
        private var previewShown = false

        suspend fun run() {
            while (!attempt()) Unit
        }

        /** True when the turn is complete, false to go round again. */
        private suspend fun attempt(): Boolean {
            val token = auth.accessToken()
            val call = client.newCall(chatRequest(token))
            inFlight.set(call)
            currentCoroutineContext().ensureActive()
            try {
                call.execute().use { response ->
                    return if (response.isSuccessful) read(response)
                    else recover(response.toApiError(), token)
                }
            } catch (e: IOException) {
                currentCoroutineContext().ensureActive() // we hung up ourselves: not a failure
                if (retryOnce()) return false
                throw if (sentences > 0) LlmException("the connection dropped mid-reply.", e) else e
            }
        }

        private fun chatRequest(token: String): Request {
            val clientInfo = JSONObject().put("app_version", appVersion)
            // The backend accepts letters only here, and nothing is lost by
            // leaving out a label it would reject (e.g. "EMO_UNKNOWN").
            mood?.takeIf { MOOD.matches(it) }?.let { clientInfo.put("mood", it.lowercase()) }
            val body = JSONObject()
                .put("turn_id", turnId)
                .put("persona_id", personaId)
                .put("message", userText)
                .put("client", clientInfo)
            conversationId?.let { body.put("conversation_id", it) }
            return Request.Builder().url("$baseUrl/v1/chat")
                .header("Authorization", "Bearer $token")
                .header("Accept", "text/event-stream")
                .post(body.toBody())
                .build()
        }

        /** A refusal before the stream opened: fix what can be fixed, else fail. */
        private suspend fun recover(error: ApiError, token: String): Boolean = when {
            error.status == 401 && !reauthorized -> {
                reauthorized = true
                auth.invalidate(token)
                false
            }
            // The backend no longer has this conversation (or it belonged to
            // an identity this install has since replaced): start a new one.
            error.status == 404 && conversationId != null && !startedOver -> {
                startedOver = true
                conversationId = null
                false
            }
            // Our own earlier attempt is still being wound down over there.
            error.code == "turn_in_flight" && inFlightWaits < MAX_IN_FLIGHT_WAITS -> {
                inFlightWaits++
                delay(retryDelayMs)
                false
            }
            else -> throw LlmException(error.message)
        }

        private suspend fun read(response: Response): Boolean {
            val source = checkNotNull(response.body).source()
            var event = ""
            val data = StringBuilder()
            while (true) {
                val line = source.readUtf8Line() ?: break
                when {
                    line.startsWith("event:") -> event = line.substring(6).trim()
                    line.startsWith("data:") -> data.append(line.substring(5).trim())
                    line.isEmpty() && data.isNotEmpty() -> {
                        val payload = JSONObject(data.toString())
                        data.clear()
                        when (handle(event, payload)) {
                            Step.DONE -> return true
                            Step.AGAIN -> return false
                            Step.MORE -> Unit
                        }
                    }
                }
            }
            throw IOException("The reply stream ended before it was complete.")
        }

        private suspend fun handle(event: String, data: JSONObject): Step {
            when (event) {
                "meta" -> if (!data.isNull("conversation_id")) {
                    conversationId = data.getString("conversation_id")
                }
                "delta" -> {
                    previewShown = true
                    emit(LlmEvent.Delta(data.getString("text")))
                }
                "sentence" -> {
                    sentences++
                    emit(LlmEvent.Sentence(data.getString("text")))
                }
                // A sentence was withheld by the output safety check, so the
                // preview has shown text that is not part of the reply.
                "guardrail" -> if (data.optString("stage") == "output") retractPreview()
                "done" -> return Step.DONE
                "error" -> {
                    if (data.optBoolean("retryable") && retryOnce()) return Step.AGAIN
                    throw LlmException(
                        data.optString("message").ifEmpty { "The backend could not finish the reply." },
                    )
                }
            }
            return Step.MORE
        }

        /**
         * The single automatic retry — only while nothing has been handed
         * over to be spoken, so the user can never hear a sentence twice.
         */
        private suspend fun retryOnce(): Boolean {
            if (retried || sentences > 0) return false
            retried = true
            retractPreview()
            delay(retryDelayMs)
            return true
        }

        private suspend fun retractPreview() {
            if (!previewShown) return
            previewShown = false
            emit(LlmEvent.Retract)
        }
    }

    private enum class Step { MORE, DONE, AGAIN }

    /** Off the main thread, with network failures turned into a readable message. */
    private suspend fun <T> reaching(block: suspend () -> T): T = withContext(Dispatchers.IO) {
        try {
            block()
        } catch (e: IOException) {
            throw unreachable(e)
        } catch (e: JSONException) {
            throw unreadable(e)
        }
    }

    private fun unreachable(cause: IOException) =
        LlmException("not reachable at $baseUrl — is it running?", cause)

    private fun unreadable(cause: JSONException) =
        LlmException("sent a reply the app could not read.", cause)

    override fun close() {
        conversationId = null
    }

    companion object {
        const val DEFAULT_PERSONA = "companion"
        private const val MAX_IN_FLIGHT_WAITS = 3
        private val MOOD = Regex("[A-Za-z]{1,16}")

        /** The one HTTP client for all backend traffic, so connections are reused. */
        fun httpClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(5, TimeUnit.SECONDS)
            // The longest quiet stretch in a healthy reply stream is the wait
            // for the first event (safety check + model start).
            .readTimeout(30, TimeUnit.SECONDS)
            .build()
    }
}
