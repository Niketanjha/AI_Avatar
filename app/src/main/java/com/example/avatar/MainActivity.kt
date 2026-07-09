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
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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
                Scaffold(modifier = Modifier.fillMaxSize()) { innerPadding ->
                    PocScreen(vm, Modifier.padding(innerPadding))
                }
            }
        }
    }
}

@Composable
fun PocScreen(vm: PocViewModel, modifier: Modifier = Modifier) {
    val state by vm.state.collectAsStateWithLifecycle()
    val modelsReady by vm.modelsReady.collectAsStateWithLifecycle()
    val llmStatus by vm.llmStatus.collectAsStateWithLifecycle()
    val llmReady by vm.llmReady.collectAsStateWithLifecycle()
    val asrStatus by vm.asrStatus.collectAsStateWithLifecycle()
    val ttsStatus by vm.ttsStatus.collectAsStateWithLifecycle()
    val asrReady by vm.asrReady.collectAsStateWithLifecycle()
    val conversationOn by vm.conversationOn.collectAsStateWithLifecycle()
    val transcript by vm.transcript.collectAsStateWithLifecycle()
    val reply by vm.reply.collectAsStateWithLifecycle()
    val avatar by vm.avatar.collectAsStateWithLifecycle()
    val llmModel by vm.llmModel.collectAsStateWithLifecycle()
    val voice by vm.voice.collectAsStateWithLifecycle()
    val avatarUrl by vm.avatarUrl.collectAsStateWithLifecycle()
    var input by rememberSaveable { mutableStateOf("") }

    val context = LocalContext.current
    val micPermission = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted -> if (granted) vm.startConversation() }

    Column(
        modifier = modifier.fillMaxSize().padding(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Box(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentAlignment = Alignment.Center,
        ) {
            if (modelsReady) {
                // Recreated whenever the avatar instance changes (render
                // surfaces are single-use); DUIX init starts on attach.
                key(avatar) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { ctx ->
                            DUIXTextureView(ctx).also { avatar.attach(it) }
                        },
                    )
                }
            }
            when (val s = state) {
                is PocState.SettingUp -> Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("${s.label} ${s.percent}%")
                    LinearProgressIndicator(
                        progress = { s.percent / 100f },
                        modifier = Modifier.padding(top = 8.dp),
                    )
                }
                PocState.AvatarLoading -> CircularProgressIndicator()
                is PocState.Error -> Text(s.message, color = MaterialTheme.colorScheme.error)
                else -> Unit // avatar visible underneath
            }
        }

        if (transcript.isNotEmpty()) {
            Text(
                "You: $transcript",
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (reply.isNotEmpty()) {
            Text(
                reply,
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.fillMaxWidth(),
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
        )
        Text("$llmStatus · $asrStatus · $ttsStatus", style = MaterialTheme.typography.labelSmall)

        // Settings: model / voice / avatar
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            val settingsEnabled = state == PocState.Ready
            SettingDropdown(
                label = "Model",
                options = vm.llmModels,
                selected = llmModel,
                enabled = settingsEnabled,
                onSelect = vm::selectLlmModel,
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
            SettingDropdown(
                label = "Avatar",
                options = vm.avatars,
                selected = avatarUrl,
                enabled = settingsEnabled,
                onSelect = vm::selectAvatar,
                modifier = Modifier.weight(1f),
            )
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
                placeholder = { Text("Say something to the tutor…") },
                enabled = llmReady && state == PocState.Ready,
            )
            Button(
                onClick = {
                    vm.sendText(input)
                    input = ""
                },
                enabled = llmReady && state == PocState.Ready && input.isNotBlank(),
            ) {
                Text("Send")
            }
        }

        Row(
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
                enabled = conversationOn || (llmReady && asrReady && state == PocState.Ready),
            ) {
                Text(if (conversationOn) "Stop talking" else "Start talking")
            }

            Button(
                onClick = { vm.speakTest() },
                enabled = state == PocState.Ready,
            ) {
                Text("Test speak")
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
