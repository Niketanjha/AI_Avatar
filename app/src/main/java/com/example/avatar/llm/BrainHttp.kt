package com.example.avatar.llm

import java.io.IOException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONObject

/** Pieces of the backend's HTTP conventions shared by auth and chat. */

internal val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()

internal fun JSONObject.toBody(): RequestBody = toString().toRequestBody(JSON_MEDIA)

/** The backend's error body: `{code, message, retryable}`. */
internal data class ApiError(
    val status: Int,
    val code: String,
    val message: String,
    val retryable: Boolean,
)

/** Reads (and thereby consumes) the body of a non-2xx response. */
internal fun Response.toApiError(): ApiError {
    val json = runCatching { JSONObject(body?.string().orEmpty()) }.getOrNull()
    return ApiError(
        status = code,
        code = json?.optString("code").orEmpty().ifEmpty { "http_$code" },
        message = json?.optString("message").orEmpty()
            .ifEmpty { "The backend answered with an error ($code)." },
        retryable = json?.optBoolean("retryable", false) ?: false,
    )
}

/** Runs the call without blocking; cancelling the coroutine cancels the call. */
internal suspend fun Call.await(): Response = suspendCancellableCoroutine { continuation ->
    continuation.invokeOnCancellation { cancel() }
    enqueue(
        object : Callback {
            override fun onResponse(call: Call, response: Response) {
                // A response nobody is waiting for any more must not leak.
                if (continuation.isActive) continuation.resume(response) else response.close()
            }

            override fun onFailure(call: Call, e: IOException) {
                if (continuation.isActive) continuation.resumeWithException(e)
            }
        },
    )
}
