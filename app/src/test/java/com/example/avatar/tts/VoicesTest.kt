package com.example.avatar.tts

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class VoicesTest {

    private fun voice(id: Int) = Voices.ALL.single { it.id == id }
    private val nicole = voice(6)
    private val kokoroHindi = voice(32)
    private val piper = voice(-1)
    private val piperHindi = voice(-2)
    private val supertonic = voice(-8)
    private val supertonicHindi = voice(-9)

    private val english = "Why is the sky blue?"
    private val hindi = "नमस्ते, आप कैसे हैं?"

    @Test
    fun `voice ids are unique because they are saved in preferences`() {
        assertEquals(Voices.ALL.size, Voices.ALL.map { it.id }.toSet().size)
    }

    @Test
    fun `saved ids of the voices that existed before keep their meaning`() {
        assertEquals("Nicole (soft)", nicole.label)
        assertEquals(6, nicole.speakerId)
        assertSame(Voices.KOKORO, nicole.model)
        assertSame(Voices.PIPER, piper.model)
    }

    @Test
    fun `English text is read by the selected voice`() {
        val installed = listOf(nicole, kokoroHindi, piper, piperHindi)
        assertSame(nicole, Voices.voiceFor(english, nicole, installed))
        assertSame(piper, Voices.voiceFor(english, piper, installed))
    }

    @Test
    fun `Hindi text goes to the Hindi voice of the same model first`() {
        val installed = listOf(nicole, kokoroHindi, piper, piperHindi, supertonic, supertonicHindi)
        assertSame(kokoroHindi, Voices.voiceFor(hindi, nicole, installed))
        assertSame(supertonicHindi, Voices.voiceFor(hindi, supertonic, installed))
    }

    @Test
    fun `a voice whose model has no Hindi borrows another installed Hindi voice`() {
        // Kokoro's Hindi voice is listed first; Piper still gets one.
        assertSame(piperHindi, Voices.voiceFor(hindi, piper, listOf(piper, piperHindi)))
        assertSame(kokoroHindi, Voices.voiceFor(hindi, piper, listOf(nicole, kokoroHindi, piper)))
    }

    @Test
    fun `a selected Hindi voice reads Hindi itself`() {
        val installed = listOf(nicole, kokoroHindi, piperHindi)
        assertSame(piperHindi, Voices.voiceFor(hindi, piperHindi, installed))
    }

    @Test
    fun `a sentence that mixes scripts counts as Hindi`() {
        val installed = listOf(piper, piperHindi)
        assertSame(piperHindi, Voices.voiceFor("Jaipur बहुत सुंदर है", piper, installed))
    }

    @Test
    fun `with no Hindi voice installed the selected voice reads everything`() {
        assertNull(Voices.hindiPartner(piper, listOf(piper)))
        assertSame(piper, Voices.voiceFor(hindi, piper, listOf(piper)))
    }

    @Test
    fun `Latin-script Hinglish stays with the selected voice`() {
        val installed = listOf(piper, piperHindi)
        assertSame(piper, Voices.voiceFor("Jaipur toh zabardast jagah hai!", piper, installed))
    }

    @Test
    fun `only voices whose model files are present are offered`() {
        val models = Files.createTempDirectory("models").toFile()
        try {
            assertTrue(Voices.installed(models).isEmpty())
            File(models, "piper").mkdirs()
            File(models, "piper/tokens.txt").writeText("x")
            File(models, "supertonic").mkdirs()
            File(models, "supertonic/tts.json").writeText("{}")
            assertEquals(listOf(-1, -8, -9), Voices.installed(models).map { it.id })
        } finally {
            models.deleteRecursively()
        }
    }
}
