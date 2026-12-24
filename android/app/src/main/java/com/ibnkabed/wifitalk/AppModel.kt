package com.ibnkabed.wifitalk

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/** One slot behind the clipboard button in the header: a title shown in the list and the text typed into the computer. */
data class Snippet(val id: String = UUID.randomUUID().toString(), val title: String = "", val text: String = "") {
    val isFilled get() = title.isNotBlank() && text.isNotEmpty()
}

data class RemoteFile(val name: String, val path: String, val isDir: Boolean, val size: Long, val modified: Double)
data class Listing(val path: String, val parent: String?, val entries: List<RemoteFile>)

/** Everything the screens show and do, the same as the iPhone app's model. */
class AppModel(private val context: Context) {
    private val prefs = context.getSharedPreferences("wifitalk", Context.MODE_PRIVATE)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    val companion = Companion()
    private val speaker = SpeakerStreamer()
    private val mic = MicStreamer { companion.sendMicrophone(it) }

    var address by mutableStateOf(prefs.getString("address", "") ?: "")
    var pin by mutableStateOf("")
    var token by mutableStateOf(prefs.getString("token", "") ?: "")
        private set
    var busy by mutableStateOf(false)
        private set
    var connected by mutableStateOf(false)
        private set
    /** The paired computer is a Mac; remembered, so the right keys show before the connection is back. */
    var isMac by mutableStateOf(prefs.getBoolean("isMac", false))
        private set
    var message by mutableStateOf("")
    var micOn by mutableStateOf(false)
        private set
    var speakerOn by mutableStateOf(false)
        private set
    val snippets = mutableStateListOf<Snippet>().apply { addAll(readSnippets()) }

    val isPaired get() = address.isNotBlank() && token.isNotBlank()

    init {
        companion.onState = { s ->
            scope.launch {
                connected = s is Companion.State.Connected
                if (connected && isMac != companion.isMac) {
                    isMac = companion.isMac
                    prefs.edit().putBoolean("isMac", isMac).apply()
                }
            }
        }
        companion.onSpeakerAudio = { speaker.push(it) }
    }

    private suspend fun link(): Companion {
        if (!companion.isConnected) {
            if (!isPaired) throw CompanionError("Pair with the computer first")
            companion.connect(address, null, token)
        }
        return companion
    }

    fun pair() = perform {
        val t = companion.connect(address, pin, null)
        token = t
        prefs.edit().putString("address", address.trim()).putString("token", t).apply()
        pin = ""
        message = "Connected to the computer"
    }

    /** Reconnects with the saved token when the app opens. */
    fun resume() { if (isPaired && !companion.isConnected) perform { link() } }

    fun reportConnection() = perform {
        link().run(listOf(action("ping")))
        message = "Connected — $address"
    }

    fun forgetPairing() {
        token = ""
        prefs.edit().remove("token").apply()
        stopAudio()
        companion.disconnect()
        message = ""
    }

    // keyboard

    private val input = Channel<List<JSONObject>>(Channel.UNLIMITED)
    init {
        scope.launch {
            for (actions in input) {
                try { link().run(actions) } catch (e: Exception) { message = e.message ?: "Error" }
            }
        }
    }

    private fun enqueue(actions: List<JSONObject>) { if (actions.isNotEmpty()) input.trySend(actions) }

    /**
     * Sends what changed in the text box: everything from the first changed character to the end is resent
     * (backspaces, then the new text), because the computer applies both at its own caret, at the end.
     * With Ctrl, Alt or Cmd held, one typed letter or digit goes as a key combination. Returns true for a combination.
     */
    fun liveEdit(old: String, new: String, modifiers: List<String>): Boolean {
        if (old == new) return false
        var prefix = 0
        while (prefix < old.length && prefix < new.length && old[prefix] == new[prefix]) prefix++
        val removed = old.codePointCount(prefix, old.length)
        val inserted = new.substring(prefix)
        val combo = modifiers.any { it != "shift" } && inserted.length == 1 &&
            inserted[0].code < 128 && inserted[0].isLetterOrDigit()
        val actions = mutableListOf<JSONObject>()
        if (modifiers.isEmpty()) {
            repeat(removed) { actions += action("keys", "k" to "backspace") }
            if (inserted.isNotEmpty()) actions += action("text", "s" to inserted)
        } else {
            val mods = modifiers.joinToString("+")
            repeat(removed) { actions += action("keys", "k" to "$mods+backspace") }
            if (combo) actions += action("keys", "k" to "$mods+${inserted.lowercase()}")
            else inserted.split("\n").forEachIndexed { i, part ->
                if (i > 0) actions += action("keys", "k" to "$mods+enter")
                if (part.isNotEmpty()) actions += action("text", "s" to part)
            }
        }
        enqueue(actions)
        return combo
    }

    fun key(key: String, modifiers: List<String> = emptyList()) =
        enqueue(listOf(action("keys", "k" to (modifiers + key).joinToString("+"))))

    fun pasteSnippet(s: Snippet) {
        if (!s.isFilled) return
        enqueue(listOf(action("text", "s" to s.text)))
        message = "Pasted: ${s.title}"
    }

    // trackpad: one batch in flight at a time; what the finger does meanwhile is folded into the next batch

    private val mouse = mutableListOf<JSONObject>()
    private var mouseInFlight = false

    fun move(dx: Double, dy: Double) = foldOrAdd("move", dx, dy)
    fun scroll(dx: Double, dy: Double) = foldOrAdd("scroll", dx, dy)
    fun click(button: String, count: Int = 1) { mouse += action("click", "b" to button, "n" to count); pump() }
    fun button(button: String, down: Boolean) { mouse += action(if (down) "down" else "up", "b" to button); pump() }

    private fun foldOrAdd(t: String, dx: Double, dy: Double) {
        val last = mouse.lastOrNull()
        if (last != null && last.optString("t") == t) {
            last.put("dx", last.optDouble("dx") + dx); last.put("dy", last.optDouble("dy") + dy)
        } else mouse += action(t, "dx" to dx, "dy" to dy)
        pump()
    }

    private fun pump() {
        if (!isPaired) { mouse.clear(); return }
        if (mouseInFlight || mouse.isEmpty()) return
        val batch = mouse.take(64).toList()
        repeat(batch.size) { mouse.removeAt(0) }
        mouseInFlight = true
        scope.launch {
            try { withContext(Dispatchers.IO) { link().send(batch) } } catch (e: Exception) { mouse.clear(); message = "The mouse can't reach the computer: ${e.message}" }
            mouseInFlight = false
            pump()
        }
    }

    // clipboard

    private val clipboard get() = context.getSystemService(ClipboardManager::class.java)

    fun copyToPC() = perform {
        val text = clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
        if (text.isEmpty()) { message = "The phone clipboard is empty"; return@perform }
        link().run(listOf(action("clip", "s" to text)))
        message = "Copied the phone clipboard to the computer"
    }

    fun getFromPC() = perform {
        val text = link().run(listOf(action("getclip"))).optString("clip")
        if (text.isEmpty()) { message = "The computer clipboard is empty"; return@perform }
        clipboard.setPrimaryClip(ClipData.newPlainText("WiFi Talk", text))
        message = "Copied the computer clipboard to the phone"
    }

    // power, audio

    fun power(what: String) = perform {
        link().run(listOf(action("power", "s" to what)))
        message = if (what == "restart") "Restarting the computer…" else "Shutting down the computer…"
    }

    fun toggleMic() = perform {
        if (micOn) {
            mic.stop(); micOn = false
            runCatching { link().run(listOf(action("mic", "on" to false))) }
            message = "Computer microphone stopped"
        } else {
            try { link().run(listOf(action("mic", "on" to true))) } catch (e: CompanionError) {
                if (e.message == "no_virtual_cable") throw CompanionError("To use the phone as the computer's microphone, install the free VB-CABLE driver on the computer (or BlackHole on a Mac), then restart WiFi Talk there")
                throw e
            }
            mic.start(); micOn = true
            message = "The phone is now the computer's microphone"
        }
    }

    fun toggleSpeaker() = perform {
        if (speakerOn) {
            speaker.stop(); speakerOn = false
            runCatching { link().run(listOf(action("speaker", "on" to false))) }
            message = "Computer sound stopped"
        } else {
            speaker.start()
            link().run(listOf(action("speaker", "on" to true)))
            speakerOn = true
            message = "Computer sound is playing on the phone"
        }
    }

    private fun stopAudio() { mic.stop(); speaker.stop(); micOn = false; speakerOn = false }

    // files in the computer's shared folder (Downloads/WiFi Talk)

    suspend fun list(path: String): Listing {
        val l = link().run(listOf(action("ls", "s" to path))).getJSONObject("listing")
        val arr = l.getJSONArray("entries")
        val entries = (0 until arr.length()).map { arr.getJSONObject(it) }.map {
            RemoteFile(it.getString("name"), it.getString("path"), it.optBoolean("is_dir"), it.optLong("size"), it.optDouble("modified"))
        }
        return Listing(l.optString("path"), if (l.isNull("parent")) null else l.optString("parent"), entries)
    }

    suspend fun download(file: RemoteFile, progress: (Float) -> Unit): File {
        val dir = File(context.filesDir, "received").apply { mkdirs() }
        val target = File(dir, file.name)
        val c = link()
        target.outputStream().use { out ->
            var got = 0L
            c.onFileChunk = { data -> out.write(data); got += data.size; progress((got.toFloat() / maxOf(1, file.size)).coerceAtMost(1f)) }
            try { c.run(listOf(action("get", "s" to file.path))) } finally { c.onFileChunk = null }
        }
        return target
    }

    suspend fun upload(name: String, size: Long, sub: String, open: () -> java.io.InputStream, progress: (Float) -> Unit) {
        val c = link()
        c.run(listOf(action("put", "s" to name, "sub" to sub)))
        withContext(Dispatchers.IO) {
            open().use { input ->
                val buf = ByteArray(256 * 1024)
                var sent = 0L
                while (true) {
                    val n = input.read(buf)
                    if (n <= 0) break
                    c.sendFileChunk(buf.copyOf(n))
                    sent += n
                    progress((sent.toFloat() / maxOf(1, size)).coerceAtMost(1f))
                }
            }
        }
        c.run(listOf(action("putend")))
    }

    // snippets

    private fun readSnippets(): List<Snippet> = runCatching {
        val a = JSONArray(prefs.getString("snippets", "[]"))
        (0 until a.length()).map { a.getJSONObject(it) }.map { Snippet(it.optString("id"), it.optString("title"), it.optString("text")) }
    }.getOrDefault(emptyList()).take(10)

    fun saveSnippets() {
        val a = JSONArray(snippets.take(10).map { JSONObject().put("id", it.id).put("title", it.title).put("text", it.text) })
        prefs.edit().putString("snippets", a.toString()).apply()
    }

    fun perform(work: suspend () -> Unit) {
        scope.launch {
            busy = true
            try { work() } catch (e: Exception) { message = e.message ?: "Error" } finally { busy = false }
        }
    }
}
