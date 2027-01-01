package com.example.avatar

import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch

/**
 * Debug-build entry points, driven over adb. This file exists only in the
 * debug source set; the release one is an empty stub.
 *
 * Voice timing test (no backend calls):
 *   adb shell am start -S -n com.example.avatar/.MainActivity \
 *     --ei bench_tts 3 [--es bench_voices "-1,-5"]
 */
object DebugHooks {
    fun onCreate(activity: ComponentActivity, vm: PocViewModel) {
        val rounds = activity.intent.getIntExtra("bench_tts", 0)
        if (rounds <= 0) return
        val only = activity.intent.getStringExtra("bench_voices")
            ?.split(',')?.mapNotNull { it.trim().toIntOrNull() }?.toSet()
        activity.intent.removeExtra("bench_tts") // not again on rotation
        activity.lifecycleScope.launch {
            VoiceBench(activity.applicationContext, vm).run(rounds, only)
        }
    }
}
