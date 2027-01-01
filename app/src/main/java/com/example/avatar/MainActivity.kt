package com.example.avatar

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.content.ContextCompat
import androidx.compose.ui.platform.LocalContext
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import ai.guiji.duix.sdk.client.render.DUIXTextureView
import com.example.avatar.ui.theme.AvatarTheme

class MainActivity : ComponentActivity() {

    private val vm: PocViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            AvatarTheme {
                Surface(modifier = Modifier.fillMaxSize()) {
                    PocScreen(vm)
                }
            }
        }
        DebugHooks.onCreate(this, vm) // empty in release builds
    }
}

// Overlay text sits on the avatar video, so colors are fixed
// (white on scrim), independent of the app light/dark theme.
private val ScrimText = Color.White
private val ScrimTextMuted = Color.White.copy(alpha = 0.7f)
private val ScrimTextFaint = Color.White.copy(alpha = 0.55f)

@Composable
fun PocScreen(vm: PocViewModel, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val modelsReady by vm.modelsReady.collectAsStateWithLifecycle()
    val llmStatus by vm.llmStatus.collectAsStateWithLifecycle()
    val asrStatus by vm.asrStatus.collectAsStateWithLifecycle()
    val ttsStatus by vm.ttsStatus.collectAsStateWithLifecycle()
    val asrReady by vm.asrReady.collectAsStateWithLifecycle()
    val conversationOn by vm.conversationOn.collectAsStateWithLifecycle()
    val transcript by vm.transcript.collectAsStateWithLifecycle()
    val reply by vm.reply.collectAsStateWithLifecycle()
    val avatar by vm.avatar.collectAsStateWithLifecycle()
    val personas by vm.personas.collectAsStateWithLifecycle()
    val persona by vm.persona.collectAsStateWithLifecycle()
    val voice by vm.voice.collectAsStateWithLifecycle()
    val avatarUrl by vm.avatarUrl.collectAsStateWithLifecycle()
    val asrEngine by vm.asrEngine.collectAsStateWithLifecycle()
    val mood by vm.mood.collectAsStateWithLifecycle()
    var input by rememberSaveable { mutableStateOf("") }
    var showSettings by rememberSaveable { mutableStateOf(false) }

    val context = LocalContext.current
    val micPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted -> if (granted) vm.startConversation() }

    Box(modifier = modifier.fillMaxSize()) {
        // Full-bleed avatar surface; renderer scale type is CROP, so the
        // video fills the screen. Recreated whenever the avatar instance
        // changes (render surfaces are single-use).
        if (modelsReady) {
            key(avatar) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { ctx ->
                        DUIXTextureView(ctx).also { avatar.attach(it) }
                    },
                )
            }
        }

        // Setup / loading / error overlays, centered
        when (val s = state) {
            is PocState.SettingUp -> Column(
                modifier = Modifier.align(Alignment.Center),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text("${s.label} ${s.percent}%")
                LinearProgressIndicator(
                    progress = { s.percent / 100f },
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
            PocState.AvatarLoading ->
                CircularProgressIndicator(Modifier.align(Alignment.Center))
            is PocState.Error -> Text(
                s.message,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(horizontal = 32.dp),
            )
            else -> Unit // avatar visible underneath
        }

        // Tiny diagnostics line pinned to the top, over the video
        Text(
            "$llmStatus · $asrStatus · $ttsStatus",
            style = MaterialTheme.typography.labelSmall,
            color = ScrimTextFaint,
            modifier = Modifier
                .align(Alignment.TopCenter)
                .statusBarsPadding()
                .padding(horizontal = 16.dp, vertical = 4.dp),
        )

        // Bottom overlay: captions + controls over a gradient scrim
        Column(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .background(
                    Brush.verticalGradient(
                        0f to Color.Transparent,
                        0.3f to Color.Black.copy(alpha = 0.45f),
                        1f to Color.Black.copy(alpha = 0.8f),
                    ),
                )
                .padding(horizontal = 16.dp)
                .navigationBarsPadding()
                .imePadding()
                .padding(top = 32.dp, bottom = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (transcript.isNotEmpty()) {
                val moodSuffix = mood?.let { " (${it.lowercase()})" } ?: ""
                Text(
                    "You$moodSuffix: $transcript",
                    style = MaterialTheme.typography.bodySmall,
                    color = ScrimTextMuted,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (reply.isNotEmpty()) {
                val replyScroll = rememberScrollState()
                LaunchedEffect(reply) { replyScroll.scrollTo(replyScroll.maxValue) }
                Text(
                    reply,
                    style = MaterialTheme.typography.bodyMedium,
                    color = ScrimText,
                    modifier = Modifier
                        .heightIn(max = 96.dp)
                        .verticalScroll(replyScroll),
                )
            }

            Text(
                when (state) {
                    is PocState.SettingUp -> "Setting up models…"
                    PocState.AvatarLoading -> "Loading avatar…"
                    PocState.Ready -> "Ready"
                    PocState.Listening -> "Listening…"
                    PocState.Thinking -> "Thinking…"
                    PocState.Speaking -> "Speaking…"
                    is PocState.Error -> "Error"
                },
                style = MaterialTheme.typography.labelLarge,
                color = ScrimTextMuted,
                modifier = Modifier.align(Alignment.CenterHorizontally),
            )

            val settingsEnabled = state == PocState.Ready
            if (showSettings) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    SettingDropdown(
                        label = "Persona",
                        options = personas,
                        selected = persona,
                        enabled = settingsEnabled,
                        onSelect = vm::selectPersona,
                        modifier = Modifier.weight(1f),
                    )
                    SettingDropdown(
                        label = "Voice",
                        options = vm.voices,
                        selected = voice,
                        enabled = settingsEnabled,
                        onSelect = vm::selectVoice,
                        modifier = Modifier.weight(1f),
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    SettingDropdown(
                        label = "Ears",
                        options = vm.asrEngines,
                        selected = asrEngine.name,
                        enabled = settingsEnabled,
                        onSelect = vm::selectAsrEngine,
                        modifier = Modifier.weight(1f),
                    )
                    SettingDropdown(
                        label = "Avatar",
                        options = vm.avatars,
                        selected = avatarUrl,
                        enabled = settingsEnabled,
                        onSelect = vm::selectAvatar,
                        modifier = Modifier.weight(1f),
                    )
                }
                OutlinedButton(
                    onClick = { vm.speakTest() },
                    enabled = settingsEnabled,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Test speak", color = ScrimText)
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it },
                    modifier = Modifier.weight(1f),
                    placeholder = { Text("Say something…", color = ScrimTextFaint) },
                    enabled = state == PocState.Ready,
                    singleLine = true,
                    shape = RoundedCornerShape(24.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedTextColor = ScrimText,
                        unfocusedTextColor = ScrimText,
                        disabledTextColor = ScrimTextFaint,
                        cursorColor = ScrimText,
                        focusedBorderColor = ScrimTextMuted,
                        unfocusedBorderColor = ScrimTextFaint,
                        disabledBorderColor = Color.White.copy(alpha = 0.25f),
                    ),
                )
                Button(
                    onClick = {
                        vm.sendText(input)
                        input = ""
                    },
                    enabled = state == PocState.Ready && input.isNotBlank(),
                ) {
                    Text("Send")
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Button(
                    onClick = {
                        if (conversationOn) {
                            vm.stopConversation()
                        } else if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO)
                            == PackageManager.PERMISSION_GRANTED
                        ) {
                            vm.startConversation()
                        } else {
                            micPermission.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    },
                    enabled = conversationOn || (asrReady && state == PocState.Ready),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(if (conversationOn) "Stop talking" else "Start talking")
                }
                IconButton(onClick = { showSettings = !showSettings }) {
                    Text(
                        "⚙",
                        style = MaterialTheme.typography.titleLarge,
                        color = if (showSettings) ScrimText else ScrimTextMuted,
                    )
                }
            }
        }
    }
}

@Composable
fun <T> SettingDropdown(
    label: String,
    options: List<Pair<String, T>>,
    selected: T,
    enabled: Boolean,
    onSelect: (T) -> Unit,
    modifier: Modifier = Modifier,
) {
    var expanded by remember { mutableStateOf(false) }
    Box(modifier) {
        OutlinedButton(
            onClick = { expanded = true },
            enabled = enabled,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(
                options.firstOrNull { it.second == selected }?.first ?: label,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                color = if (enabled) ScrimText else ScrimTextFaint,
            )
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            options.forEach { (name, value) ->
                DropdownMenuItem(
                    text = { Text(name) },
                    onClick = {
                        expanded = false
                        onSelect(value)
                    },
                )
            }
        }
    }
}
