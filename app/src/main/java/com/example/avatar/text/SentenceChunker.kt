package com.example.avatar.text

/**
 * Cuts one sentence into clause-sized units for TTS. Sentences themselves
 * arrive whole from the backend, which does the sentence splitting.
 */
object SentenceChunker {
    private val whitespace = Regex("\\s+")
    private val clauseBoundary = Regex("(?<=[,;:—–])\\s+")

    /**
     * Splits one sentence into clause-sized TTS units (at commas,
     * semicolons, colons, dashes), merging fragments shorter than
     * [minWords] and hard-splitting runs longer than [maxWords].
     * Kokoro delivers no audio until a whole unit is synthesized,
     * so smaller units mean earlier first audio and smaller gaps.
     */
    fun clauses(sentence: String, minWords: Int = 4, maxWords: Int = 16): List<String> {
        val merged = mutableListOf<String>()
        var pending = ""
        for (piece in sentence.split(clauseBoundary)) {
            pending = if (pending.isEmpty()) piece else "$pending $piece"
            if (wordCount(pending) >= minWords) {
                merged += pending
                pending = ""
            }
        }
        if (pending.isNotBlank()) {
            if (merged.isEmpty()) merged += pending
            else merged[merged.lastIndex] = "${merged.last()} $pending"
        }
        val out = mutableListOf<String>()
        for (unit in merged) {
            val words = unit.trim().split(whitespace)
            if (words.size <= maxWords) {
                out += unit.trim()
            } else {
                var i = 0
                while (i < words.size) {
                    val end = minOf(i + maxWords, words.size)
                    out += words.subList(i, end).joinToString(" ")
                    i = end
                }
            }
        }
        return out
    }

    private fun wordCount(s: String) = s.trim().split(whitespace).size
}
