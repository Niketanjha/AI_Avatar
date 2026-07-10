package com.example.avatar.text

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow

/**
 * Splits a stream of LLM text deltas into complete sentences so TTS can
 * start on sentence 1 while the model is still generating sentence 2.
 */
class SentenceChunker {

    companion object {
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

    fun chunk(deltas: Flow<String>): Flow<String> = flow {
        val buf = StringBuilder()
        deltas.collect { delta ->
            buf.append(delta)
            var end = boundary(buf)
            while (end >= 0) {
                val sentence = buf.substring(0, end + 1).trim()
                buf.delete(0, end + 1)
                if (sentence.isNotEmpty()) emit(sentence)
                end = boundary(buf)
            }
        }
        val rest = buf.toString().trim()
        if (rest.isNotEmpty()) emit(rest)
    }

    /** Index of a sentence-ending char followed by whitespace/end, or -1. */
    private fun boundary(sb: StringBuilder): Int {
        for (i in sb.indices) {
            val c = sb[i]
            if (c == '.' || c == '!' || c == '?' || c == '\n') {
                if (i == sb.length - 1 || sb[i + 1].isWhitespace()) return i
            }
        }
        return -1
    }
}
