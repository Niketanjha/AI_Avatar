package com.example.avatar.tts

import kotlin.math.PI
import kotlin.math.log10
import kotlin.math.sin
import kotlin.math.sqrt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class WavUtilTest {

    private fun tone(hz: Double, rate: Int, seconds: Double = 0.5, peak: Double = 16000.0) =
        ShortArray((rate * seconds).toInt()) { (peak * sin(2 * PI * hz * it / rate)).toInt().toShort() }

    /** Level in dB relative to a full-strength tone of the same peak, edges excluded. */
    private fun levelDb(pcm: ShortArray, peak: Double = 16000.0): Double {
        val body = pcm.slice(pcm.size / 10 until pcm.size * 9 / 10)
        val rms = sqrt(body.sumOf { it.toDouble() * it } / body.size)
        return 20 * log10(rms / (peak / sqrt(2.0)))
    }

    @Test
    fun `audio already at 16 kHz is passed through untouched`() {
        val pcm = tone(1000.0, 16000)
        assertSame(pcm, WavUtil.resampleChunkTo16k(pcm, 16000))
    }

    @Test
    fun `output length follows the rate ratio`() {
        assertEquals(8000, WavUtil.resampleChunkTo16k(ShortArray(22050), 44100).size)
        assertEquals(16000, WavUtil.resampleChunkTo16k(ShortArray(24000), 24000).size)
    }

    @Test
    fun `speech-band tones keep their level at every source rate`() {
        for (rate in listOf(22050, 24000, 44100)) {
            for (hz in listOf(300.0, 1000.0, 3000.0, 5000.0)) {
                val level = levelDb(WavUtil.resampleChunkTo16k(tone(hz, rate), rate))
                assertTrue("$hz Hz from $rate Hz came out at $level dB", level > -1.5 && level < 0.5)
            }
        }
    }

    @Test
    fun `tones above half the new rate are removed instead of folding back`() {
        // Unfiltered, a 10 kHz tone would reappear at 6 kHz at almost full level.
        for (rate in listOf(22050, 24000, 44100)) {
            for (hz in listOf(9000.0, 10000.0)) {
                val level = levelDb(WavUtil.resampleChunkTo16k(tone(hz, rate), rate))
                assertTrue("$hz Hz from $rate Hz leaked at $level dB", level < -35.0)
            }
        }
    }

    @Test
    fun `loud input does not wrap around`() {
        val loud = tone(1000.0, 24000, peak = 32767.0)
        val out = WavUtil.resampleChunkTo16k(loud, 24000)
        assertTrue(out.max() > 30000 && out.min() < -30000)
    }
}
