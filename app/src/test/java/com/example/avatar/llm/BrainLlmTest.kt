package com.example.avatar.llm

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import okhttp3.Call
import okhttp3.EventListener
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.SocketPolicy
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class BrainLlmTest {
    private val server = MockWebServer()
    private val streamOpen = CountDownLatch(1)
    private val cancelled = CountDownLatch(1)
    private val client = OkHttpClient.Builder()
        .eventListener(
            object : EventListener() {
                override fun responseHeadersEnd(call: Call, response: okhttp3.Response) {
                    if (call.request().url.encodedPath == "/v1/chat") streamOpen.countDown()
                }

                override fun canceled(call: Call) = cancelled.countDown()
            },
        )
        .build()
    private val store = MemoryAuthStore(
        AuthState("d-1", "s-1", "a-1", "r-1", System.currentTimeMillis() + 900_000),
    )
    private lateinit var llm: BrainLlm

    @Before
    fun start() {
        server.start()
        val base = server.url("").toString().trimEnd('/')
        llm = BrainLlm(base, BrainAuth(base, client, store, "1.0"), client, "1.0", retryDelayMs = 1)
    }

    @After fun stop() = server.shutdown()

    private fun request(): RecordedRequest = server.takeRequest(1, TimeUnit.SECONDS)!!

    private fun RecordedRequest.json() = JSONObject(body.readUtf8())

    private fun reply(text: String = "Hello there.") =
        sse(meta(), delta(text), sentence(0, text), done)

    private fun turn(text: String = "hi", mood: String? = null): List<LlmEvent> =
        runBlocking { llm.generate(text, mood).toList() }

    @Test
    fun `a reply arrives as preview text and cleared sentences in order`() {
        server.enqueue(
            sse(
                meta(),
                delta("Hello "),
                delta("there. How"),
                sentence(0, "Hello there."),
                delta(" are you?"),
                sentence(1, "How are you?"),
                done,
            ),
        )

        assertEquals(
            listOf(
                LlmEvent.Delta("Hello "),
                LlmEvent.Delta("there. How"),
                LlmEvent.Sentence("Hello there."),
                LlmEvent.Delta(" are you?"),
                LlmEvent.Sentence("How are you?"),
            ),
            turn(),
        )
    }

    @Test
    fun `the request names the persona and carries the token but no model key`() {
        server.enqueue(reply())

        turn("नमस्ते, कैसे हो?", mood = "HAPPY")

        val request = request()
        assertEquals("POST", request.method)
        assertEquals("/v1/chat", request.path)
        assertEquals("Bearer a-1", request.getHeader("Authorization"))
        assertEquals(null, request.getHeader("x-api-key"))
        val body = request.json()
        assertEquals("companion", body.getString("persona_id"))
        assertEquals("नमस्ते, कैसे हो?", body.getString("message"))
        assertEquals("happy", body.getJSONObject("client").getString("mood"))
        assertTrue(body.getString("turn_id").length in 8..64)
        assertFalse(body.has("conversation_id")) // first turn: the backend opens one
    }

    @Test
    fun `a mood label the backend would reject is left out`() {
        server.enqueue(reply())

        turn(mood = "EMO_UNKNOWN")

        assertFalse(request().json().getJSONObject("client").has("mood"))
    }

    @Test
    fun `later turns continue the same conversation with a new turn id`() {
        server.enqueue(sse(meta("c-7"), sentence(0, "One."), done))
        server.enqueue(reply())

        turn("first")
        turn("second")

        val first = request().json()
        val second = request().json()
        assertEquals("c-7", second.getString("conversation_id"))
        assertNotEquals(first.getString("turn_id"), second.getString("turn_id"))
    }

    @Test
    fun `changing persona starts a new conversation`() {
        server.enqueue(sse(meta("c-7"), sentence(0, "One."), done))
        server.enqueue(reply())

        turn("first")
        llm.personaId = "counsellor"
        turn("second")

        request()
        val second = request().json()
        assertEquals("counsellor", second.getString("persona_id"))
        assertFalse(second.has("conversation_id"))
    }

    @Test
    fun `a sentence withheld by the safety check voids the preview`() {
        server.enqueue(
            sse(
                meta(),
                delta("Fine. Bad thing."),
                sentence(0, "Fine."),
                "guardrail" to mapOf("stage" to "output", "action" to "suppress"),
                done,
            ),
        )

        assertEquals(
            listOf(
                LlmEvent.Delta("Fine. Bad thing."),
                LlmEvent.Sentence("Fine."),
                LlmEvent.Retract,
            ),
            turn(),
        )
    }

    @Test
    fun `a crisis reply is spoken like any other and retracts nothing`() {
        server.enqueue(
            sse(
                meta(),
                "guardrail" to mapOf("stage" to "input", "action" to "crisis"),
                sentence(0, "Please call a crisis helpline."),
                "done" to mapOf("outcome" to "crisis"),
            ),
        )

        assertEquals(listOf(LlmEvent.Sentence("Please call a crisis helpline.")), turn())
    }

    @Test
    fun `an expired sign-in is renewed and the same turn re-sent once`() {
        server.enqueue(apiError(401, "auth_failed", "Authentication failed."))
        server.enqueue(tokens("a-2", "r-2"))
        server.enqueue(reply())

        assertEquals(LlmEvent.Sentence("Hello there."), turn().last())

        val refused = request()
        assertEquals("/v1/auth/refresh", request().path)
        val accepted = request()
        assertEquals("Bearer a-1", refused.getHeader("Authorization"))
        assertEquals("Bearer a-2", accepted.getHeader("Authorization"))
        assertEquals(refused.json().getString("turn_id"), accepted.json().getString("turn_id"))
    }

    @Test
    fun `a sign-in refused twice fails instead of looping`() {
        server.enqueue(apiError(401, "auth_failed", "Authentication failed."))
        server.enqueue(tokens("a-2", "r-2"))
        server.enqueue(apiError(401, "auth_failed", "Authentication failed."))

        val failure = assertThrows(LlmException::class.java) { turn() }

        assertEquals("Authentication failed.", failure.message)
        assertEquals(3, server.requestCount)
    }

    @Test
    fun `a conversation the backend has forgotten is replaced by a new one`() {
        server.enqueue(sse(meta("c-old"), sentence(0, "One."), done))
        server.enqueue(apiError(404, "not_found", "Not found."))
        server.enqueue(sse(meta("c-new"), sentence(0, "Two."), done))
        server.enqueue(reply())

        turn("first")
        assertEquals(listOf(LlmEvent.Sentence("Two.")), turn("second"))
        turn("third")

        request()
        assertEquals("c-old", request().json().getString("conversation_id"))
        assertFalse(request().json().has("conversation_id"))
        assertEquals("c-new", request().json().getString("conversation_id"))
    }

    @Test
    fun `a failure before anything was spoken is retried once with the same turn id`() {
        server.enqueue(
            sse(
                meta(),
                delta("Hel"),
                "error" to mapOf("code" to "upstream_unavailable", "message" to "Try again.", "retryable" to true),
            ),
        )
        server.enqueue(reply())

        assertEquals(
            listOf(
                LlmEvent.Delta("Hel"),
                LlmEvent.Retract, // the half-shown preview is not part of the reply
                LlmEvent.Delta("Hello there."),
                LlmEvent.Sentence("Hello there."),
            ),
            turn(),
        )
        assertEquals(request().json().getString("turn_id"), request().json().getString("turn_id"))
    }

    @Test
    fun `a second failure is reported in the backend's own words`() {
        val failing = sse(
            meta(),
            "error" to mapOf("code" to "upstream_unavailable", "message" to "Try again.", "retryable" to true),
        )
        server.enqueue(failing)
        server.enqueue(failing)

        val failure = assertThrows(LlmException::class.java) { turn() }

        assertEquals("Try again.", failure.message)
        assertEquals(2, server.requestCount)
    }

    @Test
    fun `a failure after a sentence was spoken is never retried`() {
        server.enqueue(
            sse(
                meta(),
                sentence(0, "Hello there."),
                "error" to mapOf("code" to "upstream_unavailable", "message" to "Try again.", "retryable" to true),
            ),
        )
        val seen = mutableListOf<LlmEvent>()

        assertThrows(LlmException::class.java) {
            runBlocking { llm.generate("hi").collect { seen += it } }
        }

        assertEquals(listOf<LlmEvent>(LlmEvent.Sentence("Hello there.")), seen)
        assertEquals(1, server.requestCount) // a retry would make the user hear it twice
    }

    @Test
    fun `a failure the backend calls final is not retried`() {
        server.enqueue(
            sse(meta(), "error" to mapOf("code" to "internal_error", "message" to "Nope.", "retryable" to false)),
        )

        assertEquals("Nope.", assertThrows(LlmException::class.java) { turn() }.message)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `a dropped connection before anything was spoken is retried once`() {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
        server.enqueue(reply())

        assertEquals(LlmEvent.Sentence("Hello there."), turn().last())
        assertEquals(request().json().getString("turn_id"), request().json().getString("turn_id"))
    }

    @Test
    fun `a stream that stops without finishing counts as a dropped connection`() {
        server.enqueue(sse(meta(), delta("Hel")))
        server.enqueue(reply())

        assertEquals(LlmEvent.Sentence("Hello there."), turn().last())
        assertEquals(2, server.requestCount)
    }

    @Test
    fun `a connection lost mid-reply keeps what was spoken and says so`() {
        server.enqueue(sse(meta(), sentence(0, "Hello there.")))
        val seen = mutableListOf<LlmEvent>()

        val failure = assertThrows(LlmException::class.java) {
            runBlocking { llm.generate("hi").collect { seen += it } }
        }

        assertEquals(listOf<LlmEvent>(LlmEvent.Sentence("Hello there.")), seen)
        assertEquals("the connection dropped mid-reply.", failure.message)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `being rate limited is reported not hammered`() {
        server.enqueue(apiError(429, "rate_limited", "Too many requests. Slow down a little.", retryable = true))

        val failure = assertThrows(LlmException::class.java) { turn() }

        assertEquals("Too many requests. Slow down a little.", failure.message)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `our own earlier attempt still winding down is waited out`() {
        server.enqueue(apiError(409, "turn_in_flight", "This turn is already being processed.", retryable = true))
        server.enqueue(reply())

        assertEquals(LlmEvent.Sentence("Hello there."), turn().last())
    }

    @Test
    fun `a backend that is not running is named as the problem`() {
        server.shutdown()

        val failure = assertThrows(LlmException::class.java) { turn() }

        assertTrue(failure.message!!, failure.message!!.startsWith("not reachable at http://"))
    }

    @Test
    fun `stopping mid-reply hangs up on the backend at once`() = runBlocking {
        // The stream opens, then nothing comes for longer than the test
        // allows: the app is blocked waiting for the next event.
        server.enqueue(reply().setBodyDelay(3, TimeUnit.SECONDS))
        val listener = launch(kotlinx.coroutines.Dispatchers.Default) {
            llm.generate("hi").collect { }
        }
        assertTrue(streamOpen.await(2, TimeUnit.SECONDS))

        withTimeout(1_000) { listener.cancelAndJoin() }

        assertTrue("the HTTP call was cancelled", cancelled.await(1, TimeUnit.SECONDS))
    }

    @Test
    fun `personas are listed by id and display name`() = runBlocking {
        server.enqueue(
            MockResponse().setBody(
                """{"personas":[{"id":"companion","display_name":"Companion"},""" +
                    """{"id":"english_tutor","display_name":"English Tutor"}]}""",
            ),
        )

        assertEquals(
            listOf(Persona("companion", "Companion"), Persona("english_tutor", "English Tutor")),
            llm.personas(),
        )
        assertEquals("Bearer a-1", request().getHeader("Authorization"))
    }

    @Test
    fun `warming signs in ahead of the first turn`() = runBlocking {
        store.state = AuthState() // a brand-new install
        server.enqueue(json("device_id" to "d-1", "device_secret" to "s-1"))
        server.enqueue(tokens("a-1", "r-1"))
        server.enqueue(MockResponse().setBody("""{"status":"ok"}"""))
        val base = server.url("").toString().trimEnd('/')
        val fresh = BrainLlm(base, BrainAuth(base, client, store, "1.0"), client, "1.0")

        fresh.warm()

        assertEquals(listOf("/v1/auth/device", "/v1/auth/token", "/healthz"), List(3) { request().path })
        assertEquals("a-1", fresh.generateFirstToken())
    }

    private suspend fun BrainLlm.generateFirstToken(): String {
        server.enqueue(reply())
        generate("hi").first()
        return request().getHeader("Authorization")!!.removePrefix("Bearer ")
    }
}
