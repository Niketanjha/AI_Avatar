package com.example.avatar.text

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow

/**
 * Splits a stream of LLM text deltas into complete sentences so TTS can
 * start on sentence 1 while the model is still generating sentence 2.
 */
class SentenceChunker {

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
