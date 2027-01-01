package com.example.avatar.tts

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/** Minimal WAV read/resample/write for the TTS→Duix bridge. PCM16 only. */
object WavUtil {

    private const val TARGET_RATE = 16000

    /**
     * Reads [input] (any sample rate, mono or stereo PCM16), resamples to
     * 16kHz mono via linear interpolation, pads with trailing silence to
     * [minDurationMs], and writes a standard 44-byte-header WAV to [output].
     */
    fun resampleWavTo16kMono(input: File, output: File, minDurationMs: Int = 0) {
        val (format, pcm) = readWav(input)
        val mono = if (format.channels == 1) pcm else toMono(pcm, format.channels)
        resamplePcmTo16kWav(mono, format.sampleRate, output, minDurationMs)
    }

    /** Same as above but from raw mono PCM16 samples at [fromRate]. */
    fun resamplePcmTo16kWav(pcm: ShortArray, fromRate: Int, output: File, minDurationMs: Int = 0) {
        val resampled =
            if (fromRate == TARGET_RATE) pcm
            else resample(pcm, fromRate, TARGET_RATE)

        val minSamples = TARGET_RATE * minDurationMs / 1000
        val padded =
            if (resampled.size >= minSamples) resampled
            else resampled.copyOf(minSamples) // zero-filled tail = silence

        writeWav(output, padded, TARGET_RATE)
    }

    private data class Format(val sampleRate: Int, val channels: Int, val bitsPerSample: Int)

    private fun readWav(file: File): Pair<Format, ShortArray> {
        val bytes = file.readBytes()
        val buf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        require(bytes.size > 44 && String(bytes, 0, 4) == "RIFF" && String(bytes, 8, 4) == "WAVE") {
            "Not a WAV file: ${file.name}"
        }

        var format: Format? = null
        var dataOffset = -1
        var dataSize = 0
        var pos = 12
        while (pos + 8 <= bytes.size) {
            val chunkId = String(bytes, pos, 4)
            val chunkSize = buf.getInt(pos + 4)
            when (chunkId) {
                "fmt " -> {
                    val audioFormat = buf.getShort(pos + 8).toInt()
                    require(audioFormat == 1) { "Only PCM WAV supported (format=$audioFormat)" }
                    format = Format(
                        sampleRate = buf.getInt(pos + 12),
                        channels = buf.getShort(pos + 10).toInt(),
                        bitsPerSample = buf.getShort(pos + 22).toInt(),
                    )
                }
                "data" -> {
                    dataOffset = pos + 8
                    dataSize = chunkSize.coerceAtMost(bytes.size - dataOffset)
                }
            }
            pos += 8 + chunkSize + (chunkSize and 1)
        }

        val fmt = requireNotNull(format) { "WAV missing fmt chunk" }
        require(fmt.bitsPerSample == 16) { "Only 16-bit WAV supported (got ${fmt.bitsPerSample})" }
        require(dataOffset > 0) { "WAV missing data chunk" }

        val samples = ShortArray(dataSize / 2)
        buf.position(dataOffset)
        buf.asShortBuffer().get(samples)
        return fmt to samples
    }

    private fun toMono(pcm: ShortArray, channels: Int): ShortArray {
        val mono = ShortArray(pcm.size / channels)
        for (i in mono.indices) {
            var sum = 0
            for (c in 0 until channels) sum += pcm[i * channels + c]
            mono[i] = (sum / channels).toShort()
        }
        return mono
    }

    /** Resamples a raw mono PCM16 chunk to 16kHz (for streaming synthesis). */
    fun resampleChunkTo16k(pcm: ShortArray, fromRate: Int): ShortArray =
        if (fromRate == TARGET_RATE) pcm else resample(pcm, fromRate, TARGET_RATE)

    /**
     * Linear-interpolation resampler. When going down in rate the input is
     * low-passed first: without that, everything above half the new rate
     * (the hiss of "s" and "sh") folds back as harsh noise.
     */
    private fun resample(pcm: ShortArray, from: Int, to: Int): ShortArray {
        val source = if (from > to) lowPass(pcm, from, to) else FloatArray(pcm.size) { pcm[it].toFloat() }
        val outLen = (pcm.size.toLong() * to / from).toInt()
        val out = ShortArray(outLen)
        val ratio = from.toDouble() / to
        for (i in out.indices) {
            val src = i * ratio
            val i0 = src.toInt().coerceAtMost(source.size - 1)
            val i1 = (i0 + 1).coerceAtMost(source.size - 1)
            val frac = src - i0
            out[i] = ((source[i0] * (1 - frac)) + (source[i1] * frac))
                .coerceIn(Short.MIN_VALUE.toDouble(), Short.MAX_VALUE.toDouble()).toInt().toShort()
        }
        return out
    }

    /**
     * Hamming-windowed sinc low-pass centred just under half of [to]. The
     * tap count grows with the rate ratio so the roll-off is about 0.8 kHz
     * wide whatever the source rate.
     */
    private fun lowPass(pcm: ShortArray, from: Int, to: Int): FloatArray {
        val taps = (FILTER_TAPS_PER_RATIO * from / to) or 1 // odd, so the filter adds no shift
        val half = taps / 2
        val cutoff = CUTOFF_OF_TARGET * to / from // cycles per source sample
        val kernel = DoubleArray(taps) { n ->
            val k = n - half
            val sinc = if (k == 0) 2 * cutoff else sin(2 * PI * cutoff * k) / (PI * k)
            sinc * (0.54 - 0.46 * cos(2 * PI * n / (taps - 1)))
        }
        val gain = kernel.sum()
        for (n in kernel.indices) kernel[n] /= gain

        val out = FloatArray(pcm.size)
        for (i in pcm.indices) {
            var acc = 0.0
            val lo = maxOf(0, i - half)
            val hi = minOf(pcm.size - 1, i + half)
            for (j in lo..hi) acc += pcm[j] * kernel[j - i + half]
            out[i] = acc.toFloat()
        }
        return out
    }

    private const val FILTER_TAPS_PER_RATIO = 64
    private const val CUTOFF_OF_TARGET = 0.47 // of the target rate: 7.5 kHz for 16 kHz

    fun writeWav(file: File, pcm: ShortArray, sampleRate: Int) {
        val dataSize = pcm.size * 2
        val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        header.put("RIFF".toByteArray())
        header.putInt(36 + dataSize)
        header.put("WAVE".toByteArray())
        header.put("fmt ".toByteArray())
        header.putInt(16)
        header.putShort(1) // PCM
        header.putShort(1) // mono
        header.putInt(sampleRate)
        header.putInt(sampleRate * 2) // byte rate
        header.putShort(2) // block align
        header.putShort(16) // bits per sample
        header.put("data".toByteArray())
        header.putInt(dataSize)

        val body = ByteBuffer.allocate(dataSize).order(ByteOrder.LITTLE_ENDIAN)
        body.asShortBuffer().put(pcm)

        file.outputStream().use {
            it.write(header.array())
            it.write(body.array())
        }
    }
}
