package com.example.avatar.llm

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject

/** Everything this install needs to prove who it is to the backend. */
data class AuthState(
    val deviceId: String? = null,
    val deviceSecret: String? = null,
    val accessToken: String? = null,
    val refreshToken: String? = null,
    /** Wall-clock ms at which [accessToken] stops being accepted. */
    val accessExpiresAtMs: Long = 0,
)

interface AuthStore {
    fun read(): AuthState
    fun write(state: AuthState)
}

/**
 * Private preferences file, kept OUT of backups and device transfers (see
 * res/xml/backup_rules.xml and data_extraction_rules.xml): the backend
 * revokes a device whose old refresh token shows up again, which is exactly
 * what a restored copy would send.
 */
class PrefsAuthStore(context: Context) : AuthStore {
    private val prefs = context.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    override fun read() = AuthState(
        deviceId = prefs.getString("deviceId", null),
        deviceSecret = prefs.getString("deviceSecret", null),
        accessToken = prefs.getString("accessToken", null),
        refreshToken = prefs.getString("refreshToken", null),
        accessExpiresAtMs = prefs.getLong("accessExpiresAtMs", 0),
    )

    override fun write(state: AuthState) {
        prefs.edit()
            .putString("deviceId", state.deviceId)
            .putString("deviceSecret", state.deviceSecret)
            .putString("accessToken", state.accessToken)
            .putString("refreshToken", state.refreshToken)
            .putLong("accessExpiresAtMs", state.accessExpiresAtMs)
            .apply()
    }

    companion object {
        /** Also named in the two backup-exclusion XML files. */
        const val FILE = "brain_auth"
    }
}

/**
 * Device identity and access tokens for the backend.
 *
 * [accessToken] hands out a token that is still good, renewing it first when
 * needed. Renewal walks down a ladder, one rung per thing the backend may
 * have forgotten: refresh token → device secret → a brand-new device. Only a
 * clear "not accepted" from the backend moves down a rung; a network failure
 * is thrown as-is and leaves the stored identity untouched.
 */
class BrainAuth(
    private val baseUrl: String,
    private val client: OkHttpClient,
    private val store: AuthStore,
    private val appVersion: String,
    private val nowMs: () -> Long = System::currentTimeMillis,
) {
    private val mutex = Mutex() // one renewal at a time: refresh tokens are single-use
    private var state = store.read()

    /** A token the backend should accept. May do network I/O. */
    suspend fun accessToken(): String = mutex.withLock {
        state.accessToken?.takeIf { nowMs() < state.accessExpiresAtMs - EXPIRY_MARGIN_MS }
            ?: withContext(Dispatchers.IO) { renew() }
    }

    /** The backend refused [rejected]; make the next [accessToken] renew. */
    suspend fun invalidate(rejected: String) = mutex.withLock {
        if (state.accessToken == rejected) {
            save(state.copy(accessToken = null, accessExpiresAtMs = 0))
        }
    }

    private suspend fun renew(): String {
        state.refreshToken?.let { refresh ->
            requestTokens("/v1/auth/refresh", JSONObject().put("refresh_token", refresh))
                ?.let { return it }
            save(state.copy(refreshToken = null))
        }
        tokensFromSecret()?.let { return it }
        register()
        return tokensFromSecret()
            ?: throw LlmException("The backend refused a newly registered device.")
    }

    private suspend fun tokensFromSecret(): String? {
        val id = state.deviceId ?: return null
        val secret = state.deviceSecret ?: return null
        return requestTokens(
            "/v1/auth/token",
            JSONObject().put("device_id", id).put("device_secret", secret),
        )
    }

    private suspend fun register() {
        val body = JSONObject().put("platform", "android").put("app_version", appVersion)
        post("/v1/auth/device", body).use { response ->
            if (!response.isSuccessful) throw LlmException(response.toApiError().message)
            val json = JSONObject(response.body?.string().orEmpty())
            save(
                AuthState(
                    deviceId = json.getString("device_id"),
                    deviceSecret = json.getString("device_secret"),
                ),
            )
        }
    }

    /** Stores and returns the new access token; null if the credential was not accepted. */
    private suspend fun requestTokens(path: String, body: JSONObject): String? {
        post(path, body).use { response ->
            if (response.code in NOT_ACCEPTED) return null
            if (!response.isSuccessful) throw LlmException(response.toApiError().message)
            val json = JSONObject(response.body?.string().orEmpty())
            val access = json.getString("access_token")
            save(
                state.copy(
                    accessToken = access,
                    refreshToken = json.getString("refresh_token"),
                    accessExpiresAtMs = nowMs() + json.getLong("expires_in") * 1000,
                ),
            )
            return access
        }
    }

    private suspend fun post(path: String, body: JSONObject) =
        client.newCall(Request.Builder().url(baseUrl + path).post(body.toBody()).build()).await()

    private fun save(next: AuthState) {
        state = next
        store.write(next)
    }

    private companion object {
        /** Renew this long before expiry, so a turn never starts on a dying token. */
        const val EXPIRY_MARGIN_MS = 60_000L

        /** "This credential is not (or no longer) valid" — try the next rung. */
        val NOT_ACCEPTED = setOf(401, 403, 404, 422)
    }
}
