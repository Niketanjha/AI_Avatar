package com.example.avatar.audio

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive

/**
 * Mic capture: 16kHz mono PCM as 512-sample float frames (Silero's window).
 * VOICE_COMMUNICATION source enables platform echo cancellation so the
 * avatar's own voice doesn't feed back into ASR; AEC/NS forced on as backup.
 */
class AudioCapture {

    companion object {
        const val SAMPLE_RATE = 16000
        const val FRAME_SIZE = 512
    }

    @SuppressLint("MissingPermission") // RECORD_AUDIO checked by caller
    fun frames(): Flow<FloatArray> = flow {
        val minBuf = AudioRecord.getMinBufferSize(
            SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,
            SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            maxOf(minBuf, FRAME_SIZE * 4),
        )
        check(record.state == AudioRecord.STATE_INITIALIZED) { "AudioRecord init failed" }

        if (AcousticEchoCanceler.isAvailable()) {
            AcousticEchoCanceler.create(record.audioSessionId)?.enabled = true
        }
        if (NoiseSuppressor.isAvailable()) {
            NoiseSuppressor.create(record.audioSessionId)?.enabled = true
        }

        record.startRecording()
        try {
            val buf = ShortArray(FRAME_SIZE)
            while (currentCoroutineContext().isActive) {
                var filled = 0
                while (filled < FRAME_SIZE) {
                    val n = record.read(buf, filled, FRAME_SIZE - filled)
                    if (n <= 0) break
                    filled += n
                }
                if (filled == 0) continue
                val frame = FloatArray(filled) { buf[it] / 32768f }
                emit(frame)
            }
        } finally {
            record.stop()
            record.release()
        }
    }.flowOn(Dispatchers.IO)
}
