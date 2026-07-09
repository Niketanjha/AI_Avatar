package com.example.avatar.setup

import android.content.Context
import ai.guiji.duix.sdk.client.VirtualModelUtil
import com.example.avatar.BuildConfig
import java.io.File
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine

/**
 * First-run download of the Duix base config (gj_dh_res) and one avatar
 * model into getExternalFilesDir("duix")/model/ via VirtualModelUtil.
 */
object ModelSetup {

    // Served from MODEL_BASE_URL (dev: local server via adb reverse; later: CDN).
    // NOTE: the SDK derives the on-device model dir from the zip filename
    // (e.g. "bendi3_20240518"), so keep filenames stable when moving hosts.
    const val BASE_CONFIG_URL = "${BuildConfig.MODEL_BASE_URL}/gj_dh_res.zip"
    const val AVATAR_MODEL_URL = "${BuildConfig.MODEL_BASE_URL}/Lily.zip"

    data class Progress(val label: String, val percent: Int)

    fun isReady(context: Context, avatarUrl: String): Boolean =
        VirtualModelUtil.checkBaseConfig(context) &&
            VirtualModelUtil.checkModel(context, avatarUrl)

    /** Downloads whatever is missing for [avatarUrl]. Throws on failure. */
    suspend fun ensureModels(context: Context, avatarUrl: String, onProgress: (Progress) -> Unit) {
        if (!VirtualModelUtil.checkBaseConfig(context)) {
            downloadBase(context, onProgress)
        }
        if (!VirtualModelUtil.checkModel(context, avatarUrl)) {
            downloadAvatar(context, avatarUrl, onProgress)
        }
    }

    private suspend fun downloadBase(context: Context, onProgress: (Progress) -> Unit) =
        suspendCancellableCoroutine { cont ->
            VirtualModelUtil.baseConfigDownload(context, BASE_CONFIG_URL,
                callback(cont::resume, cont::resumeWithException) { pct, unzip ->
                    onProgress(Progress(if (unzip) "Unpacking base config" else "Downloading base config", pct))
                })
        }

    private suspend fun downloadAvatar(
        context: Context,
        avatarUrl: String,
        onProgress: (Progress) -> Unit,
    ) = suspendCancellableCoroutine { cont ->
            VirtualModelUtil.modelDownload(context, avatarUrl,
                callback(cont::resume, cont::resumeWithException) { pct, unzip ->
                    onProgress(Progress(if (unzip) "Unpacking avatar" else "Downloading avatar", pct))
                })
        }

    private fun callback(
        onDone: (Unit) -> Unit,
        onFail: (Throwable) -> Unit,
        progress: (percent: Int, unzip: Boolean) -> Unit,
    ) = object : VirtualModelUtil.ModelDownloadCallback {
        override fun onDownloadProgress(url: String, current: Long, total: Long) {
            if (total > 0) progress(((current * 100) / total).toInt(), false)
        }

        override fun onUnzipProgress(url: String, current: Long, total: Long) {
            if (total > 0) progress(((current * 100) / total).toInt(), true)
        }

        override fun onDownloadComplete(url: String, dir: File) = onDone(Unit)

        override fun onDownloadFail(url: String, code: Int, msg: String) =
            onFail(IllegalStateException("Model download failed ($code): $msg"))
    }
}
