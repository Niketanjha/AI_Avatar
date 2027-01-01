package com.example.avatar

import androidx.activity.ComponentActivity

/** Release builds carry no debug entry points. */
object DebugHooks {
    @Suppress("UNUSED_PARAMETER")
    fun onCreate(activity: ComponentActivity, vm: PocViewModel) = Unit
}
