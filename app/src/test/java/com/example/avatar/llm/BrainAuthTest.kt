package com.example.avatar.llm

import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Before
import org.junit.Test

class BrainAuthTest {
    private val server = MockWebServer()
    private val client = OkHttpClient()
    private var now = 1_000_000L

    @Before fun start() = server.start()

    @After fun stop() = server.shutdown()

    private fun auth(store: AuthStore) =
        BrainAuth(server.url("").toString().trimEnd('/'), client, store, "1.0") { now }

    private val signedIn = AuthState(
        deviceId = "d-1",
        deviceSecret = "s-1",
        accessToken = "a-1",
        refreshToken = "r-1",
        accessExpiresAtMs = now + 900_000,
    )

    private fun path() = server.takeRequest(1, TimeUnit.SECONDS)!!.path

    @Test
    fun `first use registers a device then signs in and remembers both`() = runBlocking {
        server.enqueue(json("device_id" to "d-1", "device_secret" to "s-1"))
        server.enqueue(tokens("a-1", "r-1"))
        val store = MemoryAuthStore()
        val auth = auth(store)

        assertEquals("a-1", auth.accessToken())
        assertEquals("a-1", auth.accessToken()) // still valid: no second trip

        assertEquals(2, server.requestCount)
        assertEquals("/v1/auth/device", path())
        val tokenRequest = server.takeRequest()
        assertEquals("/v1/auth/token", tokenRequest.path)
        val sent = JSONObject(tokenRequest.body.readUtf8())
        assertEquals("d-1", sent.getString("device_id"))
        assertEquals("s-1", sent.getString("device_secret"))
        assertEquals(
            AuthState("d-1", "s-1", "a-1", "r-1", accessExpiresAtMs = now + 900_000),
            store.state,
        )
    }

    @Test
    fun `a token about to expire is renewed with the refresh token`() = runBlocking {
        server.enqueue(tokens("a-2", "r-2"))
        val store = MemoryAuthStore(signedIn)
        val auth = auth(store)
        now += 900_000 - 30_000 // 30 s of life left: inside the safety margin

        assertEquals("a-2", auth.accessToken())

        val request = server.takeRequest()
        assertEquals("/v1/auth/refresh", request.path)
        assertEquals("r-1", JSONObject(request.body.readUtf8()).getString("refresh_token"))
        assertEquals("r-2", store.state.refreshToken) // single-use token replaced
        assertEquals("d-1", store.state.deviceId)
    }

    @Test
    fun `a refused refresh token falls back to the device secret`() = runBlocking {
        server.enqueue(apiError(401, "refresh_reused", "Session revoked. Re-authenticate."))
        server.enqueue(tokens("a-2", "r-2"))
        val store = MemoryAuthStore(signedIn.copy(accessExpiresAtMs = 0))

        assertEquals("a-2", auth(store).accessToken())

        assertEquals("/v1/auth/refresh", path())
        assertEquals("/v1/auth/token", path())
        assertEquals("d-1", store.state.deviceId) // same identity, memory kept
    }

    @Test
    fun `a device the backend no longer knows registers again`() = runBlocking {
        server.enqueue(apiError(401, "auth_failed", "Authentication failed.")) // refresh
        server.enqueue(apiError(401, "auth_failed", "Authentication failed.")) // secret
        server.enqueue(json("device_id" to "d-2", "device_secret" to "s-2"))
        server.enqueue(tokens("a-9", "r-9"))
        val store = MemoryAuthStore(signedIn.copy(accessExpiresAtMs = 0))

        assertEquals("a-9", auth(store).accessToken())

        assertEquals(
            listOf("/v1/auth/refresh", "/v1/auth/token", "/v1/auth/device", "/v1/auth/token"),
            List(4) { path() },
        )
        assertEquals("d-2", store.state.deviceId)
    }

    @Test
    fun `a rejected token is renewed on the next request`() = runBlocking {
        server.enqueue(tokens("a-2", "r-2"))
        val auth = auth(MemoryAuthStore(signedIn))

        auth.invalidate("a-1")

        assertEquals("a-2", auth.accessToken())
    }

    @Test
    fun `rejecting a token that was already replaced changes nothing`() = runBlocking {
        val auth = auth(MemoryAuthStore(signedIn))

        auth.invalidate("a-0")

        assertEquals("a-1", auth.accessToken())
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `an unreachable backend never costs the stored identity`() {
        val store = MemoryAuthStore(signedIn.copy(accessExpiresAtMs = 0))
        val auth = auth(store)
        server.shutdown()

        assertThrows(IOException::class.java) { runBlocking { auth.accessToken() } }

        assertEquals("d-1", store.state.deviceId)
        assertEquals("s-1", store.state.deviceSecret)
        assertEquals("r-1", store.state.refreshToken)
    }

    @Test
    fun `a backend that is struggling is reported and the refresh token kept`() {
        server.enqueue(apiError(503, "upstream_unavailable", "Please try again.", retryable = true))
        val store = MemoryAuthStore(signedIn.copy(accessExpiresAtMs = 0))

        val failure = assertThrows(LlmException::class.java) {
            runBlocking { auth(store).accessToken() }
        }

        assertEquals("Please try again.", failure.message)
        assertEquals("r-1", store.state.refreshToken)
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `simultaneous callers share one renewal`() = runBlocking {
        // A refresh token works once: two renewals in parallel would have the
        // backend revoke the device.
        server.enqueue(tokens("a-2", "r-2").setBodyDelay(200, TimeUnit.MILLISECONDS))
        val auth = auth(MemoryAuthStore(signedIn.copy(accessExpiresAtMs = 0)))

        val got = List(5) { async(Dispatchers.Default) { auth.accessToken() } }.awaitAll()

        assertEquals(List(5) { "a-2" }, got)
        assertEquals(1, server.requestCount)
    }
}
