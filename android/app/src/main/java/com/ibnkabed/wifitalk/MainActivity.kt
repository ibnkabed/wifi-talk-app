package com.ibnkabed.wifitalk

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : ComponentActivity() {
    private lateinit var model: AppModel

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        model = AppModel(applicationContext)
        setContent { WiFiTalkTheme { Root(model) } }
    }

    override fun onResume() {
        super.onResume()
        model.resume()
    }
}

private val Ink = Color(0xFF060B14)
private val Key = Color(0xFF141D2E)
private val KeyText = Color(0xFFC7D4E6)
private val Cyan = Color(0xFF32C5E8)

@Composable
fun WiFiTalkTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = darkColorScheme(primary = Cyan, background = Ink, surface = Ink), content = content)
}

@Composable
fun Root(model: AppModel) {
    var screen by remember { mutableStateOf("main") }
    Surface(Modifier.fillMaxSize(), color = Ink) {
        Box(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
            when {
                !model.isPaired -> PairScreen(model)
                screen == "settings" -> { BackHandler { screen = "main" }; SettingsScreen(model) { screen = "main" } }
                screen == "files" -> { BackHandler { screen = "main" }; FilesScreen(model) { screen = "main" } }
                else -> MainScreen(model, open = { screen = it })
            }
        }
    }
}

// pairing

@Composable
fun PairScreen(model: AppModel) {
    Column(Modifier.fillMaxSize().padding(24.dp).verticalScroll(rememberScrollState()),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        Box(Modifier.size(64.dp).background(Color(0xFF0E3A5A), CircleShape), contentAlignment = Alignment.Center) {
            Icon(Icons.Filled.GraphicEq, null, tint = Cyan, modifier = Modifier.size(34.dp))
        }
        Spacer(Modifier.height(16.dp))
        Text("WiFi Talk", fontSize = 30.sp, fontWeight = FontWeight.Bold, color = Color.White)
        Text("Your computer's keyboard, trackpad and sound in one app", color = KeyText, textAlign = TextAlign.Center)
        Spacer(Modifier.height(20.dp))
        Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF0E1522))) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(model.address, { model.address = it }, label = { Text("Computer address, e.g. 192.168.1.20") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    modifier = Modifier.fillMaxWidth().testTag("address"))
                OutlinedTextField(model.pin, { model.pin = it.filter(Char::isDigit).take(6) }, label = { Text("Pairing PIN — 6 digits") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth().testTag("pin"))
                Button({ model.pair() }, enabled = !model.busy && model.address.isNotBlank() && model.pin.length == 6,
                    modifier = Modifier.fillMaxWidth().testTag("connect")) {
                    Icon(Icons.Filled.Link, null); Spacer(Modifier.width(6.dp)); Text("Connect")
                }
            }
        }
        if (model.message.isNotEmpty()) Text(model.message, color = KeyText, fontSize = 13.sp, modifier = Modifier.padding(top = 12.dp), textAlign = TextAlign.Center)
        Text("Run WiFi Talk on the computer, Windows or Mac: its window shows the address and the PIN.", color = KeyText.copy(alpha = 0.6f),
            fontSize = 12.sp, modifier = Modifier.padding(top = 18.dp), textAlign = TextAlign.Center)
        Text("Not on the computer yet? Open the link on it, or send it there:", color = KeyText.copy(alpha = 0.6f),
            fontSize = 12.sp, modifier = Modifier.padding(top = 12.dp), textAlign = TextAlign.Center)
        ComputerAppRows()
    }
}

// the main screen

@Composable
fun MainScreen(model: AppModel, open: (String) -> Unit) {
    val context = LocalContext.current
    var modifiers by remember { mutableStateOf(setOf<String>()) }
    var confirm by remember { mutableStateOf<String?>(null) }
    var snippetsOpen by remember { mutableStateOf(false) }
    // a hidden first character lets a backspace in an empty box reach the computer
    val sentinel = "​"
    var field by remember { mutableStateOf(TextFieldValue(sentinel, TextRange(1))) }
    val active = { listOf("shift", "ctrl", "alt", "cmd").filter { it in modifiers } }
    fun fire(key: String) { model.key(key, active()); modifiers = emptySet() }
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) model.toggleMic() else model.message = "WiFi Talk needs the microphone permission for this"
    }

    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // header
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Icon(Icons.Filled.GraphicEq, null, tint = Cyan, modifier = Modifier.size(24.dp))
            Text("WiFi Talk", fontWeight = FontWeight.Bold, color = Color.White, modifier = Modifier.weight(1f))
            HeaderButton(if (model.connected) Icons.Filled.Wifi else Icons.Filled.WifiOff,
                if (model.connected) Color(0xFF3DDC84) else Color(0xFFFF5A5A), "connection") { model.reportConnection() }
            Box {
                HeaderButton(Icons.Filled.ContentPasteGo, Cyan, "snippets") {
                    if (model.snippets.none { it.isFilled }) open("settings") else snippetsOpen = true
                }
                DropdownMenu(snippetsOpen, { snippetsOpen = false }) {
                    model.snippets.filter { it.isFilled }.forEach { s ->
                        DropdownMenuItem({ Text(s.title, maxLines = 1, overflow = TextOverflow.Ellipsis) }, { snippetsOpen = false; model.pasteSnippet(s) })
                    }
                }
            }
            HeaderButton(Icons.Filled.RestartAlt, Color(0xFFFF9F43), "restart") { confirm = "restart" }
            HeaderButton(Icons.Filled.PowerSettingsNew, Color(0xFFFF5A5A), "shutdown") { confirm = "shutdown" }
            HeaderButton(Icons.Filled.Settings, KeyText, "settings") { open("settings") }
        }

        // the live text box: what you type goes straight to the computer
        Box(Modifier.fillMaxWidth().height(110.dp).background(Color(0xFF0A111C), RoundedCornerShape(12.dp))
            .border(1.dp, Color.White.copy(alpha = 0.09f), RoundedCornerShape(12.dp))) {
            TextField(field, { nv ->
                var v = nv
                if (!v.text.startsWith(sentinel)) {
                    // the hidden character was erased: the computer gets a backspace, the box keeps its text
                    model.key("backspace", active()); modifiers = emptySet()
                    v = TextFieldValue(sentinel + v.text, TextRange(v.selection.start + 1))
                    field = v
                    return@TextField
                }
                val old = field.text.removePrefix(sentinel)
                val new = v.text.removePrefix(sentinel)
                val combo = model.liveEdit(old, new, active())
                if (active().isNotEmpty()) modifiers = emptySet()
                field = if (combo) field else v
            }, modifier = Modifier.fillMaxSize().testTag("textBox"),
                colors = TextFieldDefaults.colors(focusedContainerColor = Color.Transparent, unfocusedContainerColor = Color.Transparent,
                    focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent))
            IconButton({ field = TextFieldValue(sentinel, TextRange(1)) }, Modifier.align(Alignment.BottomEnd).testTag("clear")) {
                Icon(Icons.Filled.CleaningServices, "Clear this box only", tint = KeyText.copy(alpha = 0.6f))
            }
        }

        // clipboard and files
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
            ActionButton("Copy to computer", Icons.Filled.ContentCopy, "copyToPC", Modifier.weight(1f)) { model.copyToPC() }
            Box(Modifier.size(48.dp).background(Cyan.copy(alpha = 0.75f), CircleShape).clickable { open("files") }.testTag("files"),
                contentAlignment = Alignment.Center) { Icon(Icons.Filled.Folder, "Transfer files", tint = Color.White) }
            ActionButton("Get from computer", Icons.Filled.ContentPaste, "getFromPC", Modifier.weight(1f)) { model.getFromPC() }
        }
        Text(model.message.ifEmpty { "What you type goes straight to the active field on the computer" }, color = KeyText.copy(alpha = 0.7f),
            fontSize = 11.sp, textAlign = TextAlign.Center, maxLines = 2, modifier = Modifier.fillMaxWidth().testTag("status"))

        // microphone, arrows, speaker
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                RemoteKey(if (model.micOn) Icons.Filled.Mic else Icons.Filled.MicNone, "mic", if (model.micOn) Color(0xFF2EB872) else null) {
                    if (model.micOn || ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) model.toggleMic()
                    else micPermission.launch(Manifest.permission.RECORD_AUDIO)
                }
                RemoteKey(Icons.Filled.ArrowUpward, "up") { fire("up") }
                RemoteKey(Icons.Filled.Headphones, "speaker", if (model.speakerOn) Cyan else null) { model.toggleSpeaker() }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                RemoteKey(Icons.Filled.ArrowBack, "left") { fire("left") }
                RemoteKey(Icons.Filled.ArrowDownward, "down") { fire("down") }
                RemoteKey(Icons.Filled.ArrowForward, "right") { fire("right") }
            }
        }

        Trackpad(model, Modifier.fillMaxWidth().weight(1f))

        // modifier keys
        Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            TextKey("Tab ⇥", false, "key-tab", Modifier.weight(1f)) { fire("tab") }
            // a Mac's own keys: Control, Option and Command, in the order of its keyboard
            val keys = if (model.isMac) listOf("Ctrl ⌃" to "ctrl", "Opt ⌥" to "alt", "Cmd ⌘" to "cmd", "Shift ⇧" to "shift")
                else listOf("Alt" to "alt", "Shift ⇧" to "shift", "Ctrl" to "ctrl")
            for ((label, m) in keys) {
                TextKey(label, m in modifiers, "key-$m", Modifier.weight(1f)) { modifiers = if (m in modifiers) modifiers - m else modifiers + m }
            }
            TextKey("Esc", false, "key-esc", Modifier.weight(1f)) { fire("escape") }
        }
    }

    confirm?.let { what ->
        val restart = what == "restart"
        AlertDialog(onDismissRequest = { confirm = null },
            title = { Text(if (restart) "Restart the computer?" else "Shut down the computer?") },
            text = { Text(if (restart) "The computer will restart now." else "The computer will shut down now.") },
            confirmButton = { TextButton({ confirm = null; model.power(what) }) { Text(if (restart) "Restart" else "Shut down", color = Color(0xFFFF5A5A)) } },
            dismissButton = { TextButton({ confirm = null }) { Text("Cancel") } })
    }
}

@Composable
private fun HeaderButton(icon: ImageVector, tint: Color, tag: String, onClick: () -> Unit) {
    Box(Modifier.size(32.dp).background(Color.White.copy(alpha = 0.06f), RoundedCornerShape(8.dp)).clickable(onClick = onClick).testTag(tag),
        contentAlignment = Alignment.Center) { Icon(icon, tag, tint = tint, modifier = Modifier.size(18.dp)) }
}

@Composable
private fun ActionButton(title: String, icon: ImageVector, tag: String, modifier: Modifier, onClick: () -> Unit) {
    Row(modifier.height(42.dp).background(Color(0xFF0E1A2C), RoundedCornerShape(10.dp))
        .border(1.dp, Color.White.copy(alpha = 0.1f), RoundedCornerShape(10.dp)).clickable(onClick = onClick).testTag(tag),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = KeyText, modifier = Modifier.size(15.dp)); Spacer(Modifier.width(5.dp))
        Text(title, color = KeyText, fontSize = 11.sp, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

@Composable
private fun RemoteKey(icon: ImageVector, tag: String, activeColor: Color? = null, onClick: () -> Unit) {
    Box(Modifier.size(68.dp, 50.dp).background(activeColor?.copy(alpha = 0.8f) ?: Key, RoundedCornerShape(10.dp))
        .border(1.dp, activeColor ?: Color.White.copy(alpha = 0.1f), RoundedCornerShape(10.dp)).clickable(onClick = onClick).testTag(tag),
        contentAlignment = Alignment.Center) { Icon(icon, tag, tint = if (activeColor != null) Color.White else KeyText) }
}

@Composable
private fun TextKey(title: String, active: Boolean, tag: String, modifier: Modifier, onClick: () -> Unit) {
    Box(modifier.height(42.dp).background(if (active) Cyan.copy(alpha = 0.16f) else Key, RoundedCornerShape(9.dp))
        .border(1.dp, if (active) Cyan.copy(alpha = 0.55f) else Color.White.copy(alpha = 0.1f), RoundedCornerShape(9.dp))
        .clickable(onClick = onClick).testTag(tag), contentAlignment = Alignment.Center) {
        Text(title, color = if (active) Cyan else KeyText, fontSize = 12.sp, fontWeight = FontWeight.Bold)
    }
}

// settings

@Composable
fun SettingsScreen(model: AppModel, close: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("WiFi Talk", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Color.White, modifier = Modifier.weight(1f))
            TextButton(close, Modifier.testTag("done")) { Text("Done") }
        }
        Section("Connection") {
            Row { Text("Computer", color = KeyText, modifier = Modifier.weight(1f)); Text(model.address, color = Color.White) }
            Row { Text("Status", color = KeyText, modifier = Modifier.weight(1f)); Text(if (model.connected) "Connected" else "Not connected", color = Color.White) }
            TextButton({ model.forgetPairing(); close() }) { Text("Forget pairing", color = Color(0xFFFF5A5A)) }
        }
        Section("Paste button: saved texts (${model.snippets.size} of 10)") {
            model.snippets.forEachIndexed { i, s ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(s.title, { model.snippets[i] = s.copy(title = it); model.saveSnippets() }, label = { Text("Title") },
                        singleLine = true, modifier = Modifier.weight(1f))
                    IconButton({ model.snippets.removeAt(i); model.saveSnippets() }) { Icon(Icons.Filled.Delete, "Delete", tint = Color(0xFFFF5A5A)) }
                }
                OutlinedTextField(s.text, { model.snippets[i] = s.copy(text = it); model.saveSnippets() }, label = { Text("Text to paste") },
                    minLines = 1, maxLines = 6, modifier = Modifier.fillMaxWidth())
            }
            if (model.snippets.size < 10) TextButton({ model.snippets.add(Snippet()); model.saveSnippets() }) {
                Icon(Icons.Filled.Add, null); Text("Add a text")
            }
            Text("The turquoise clipboard button at the top lists the filled texts; one tap types a text into the computer's active window.",
                color = KeyText.copy(alpha = 0.7f), fontSize = 12.sp)
        }
        Section("Audio") {
            Row { Text("Computer microphone", color = KeyText, modifier = Modifier.weight(1f)); Text(if (model.micOn) "On" else "Off", color = Color.White) }
            Row { Text("Computer sound", color = KeyText, modifier = Modifier.weight(1f)); Text(if (model.speakerOn) "On" else "Off", color = Color.White) }
            Text("The microphone key makes the phone the computer's microphone (it needs the free VB-CABLE driver there, or BlackHole on a Mac). The headphones key plays the computer's sound on the phone.",
                color = KeyText.copy(alpha = 0.7f), fontSize = 12.sp)
        }
        Section("On your computer") {
            ComputerAppRows()
            Text("Open the link on the computer, or send it there with the share button.", color = KeyText.copy(alpha = 0.7f), fontSize = 12.sp)
        }
        Section("Support") {
            val page = LocalContext.current
            TextButton({ Support.open(page) }) { Text("Report a problem or ask a question") }
        }
        Section("About") {
            Text("WiFi Talk turns your phone into your Windows or Mac computer's keyboard, trackpad, microphone and speaker, over your Wi-Fi.", color = Color.White)
            val ctx = LocalContext.current
            TextButton({ ctx.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse("https://github.com/ibnkabed/wifi-talk-app"))) }) {
                Text("Source code on GitHub")
            }
            Text("Copyright (c) 2026 IbnKabed · ${BuildConfig.VERSION_NAME}", color = KeyText.copy(alpha = 0.6f), fontSize = 12.sp)
        }
    }
}

@Composable
private fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
    Text(title, color = Cyan, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
    Card(colors = CardDefaults.cardColors(containerColor = Color(0xFF0E1522)), modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

// files in the computer's shared folder

@Composable
fun FilesScreen(model: AppModel, close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var path by remember { mutableStateOf("") }
    var listing by remember { mutableStateOf<Listing?>(null) }
    var status by remember { mutableStateOf("") }
    var progress by remember { mutableStateOf<Float?>(null) }
    fun load() = scope.launch {
        try { listing = model.list(path); status = "" } catch (e: Exception) { status = e.message ?: "Error" }
    }
    LaunchedEffect(path) { load() }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        var name = "file"; var size = 0L
        context.contentResolver.query(uri, null, null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                c.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let { name = c.getString(it) }
                c.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 }?.let { size = c.getLong(it) }
            }
        }
        scope.launch {
            try {
                model.upload(name, size, path, { context.contentResolver.openInputStream(uri)!! }) { progress = it }
                status = "Sent $name to the computer"
                load()
            } catch (e: Exception) { status = e.message ?: "Error" }
            progress = null
        }
    }
    Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(close) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Color.White) }
            Text("Files", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Color.White, modifier = Modifier.weight(1f))
            Button({ pick.launch(arrayOf("*/*")) }, Modifier.testTag("send")) { Icon(Icons.Filled.Upload, null); Spacer(Modifier.width(4.dp)); Text("Send") }
        }
        Text("Downloads/WiFi Talk on the computer" + (if (path.isNotEmpty()) " › $path" else ""), color = KeyText, fontSize = 12.sp)
        progress?.let { LinearProgressIndicator({ it }, Modifier.fillMaxWidth()) }
        if (status.isNotEmpty()) Text(status, color = KeyText, fontSize = 12.sp)
        val l = listing
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (l?.parent != null) item {
                FileRow(Icons.Filled.ArrowUpward, "..", "Up") { path = l.parent }
            }
            items(l?.entries ?: emptyList()) { f ->
                val when_ = SimpleDateFormat("d MMM · HH:mm", Locale.US).format(Date((f.modified * 1000).toLong()))
                FileRow(if (f.isDir) Icons.Filled.Folder else Icons.Filled.Description, f.name, if (f.isDir) "Folder" else "${sizeLabel(f.size)} · $when_") {
                    if (f.isDir) path = f.path
                    else scope.launch {
                        try {
                            val file = model.download(f) { progress = it }
                            status = "Received ${f.name}"
                            val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file)
                            context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("*/*")
                                .putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), f.name))
                        } catch (e: Exception) { status = e.message ?: "Error" }
                        progress = null
                    }
                }
            }
            if (l != null && l.entries.isEmpty()) item { Text("The folder is empty.", color = KeyText) }
        }
    }
}

@Composable
private fun FileRow(icon: ImageVector, name: String, detail: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(Color(0xFF0E1522), RoundedCornerShape(10.dp)).clickable(onClick = onClick).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = Cyan); Spacer(Modifier.width(10.dp))
        Column { Text(name, color = Color.White, fontWeight = FontWeight.SemiBold); Text(detail, color = KeyText, fontSize = 11.sp) }
    }
}

private fun sizeLabel(size: Long): String {
    val units = listOf("bytes", "KB", "MB", "GB")
    var v = size.toDouble(); var i = 0
    while (v >= 1024 && i < units.size - 1) { v /= 1024; i++ }
    return if (i == 0) "$size bytes" else String.format(Locale.US, "%.1f %s", v, units[i])
}
