package com.ibnkabed.wifitalk

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import java.io.DataInputStream
import java.io.IOException
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

class CompanionError(message: String) : Exception(message)

/**
 * The connection to the WiFi Talk companion on the computer: one TCP connection on the local Wi-Fi, the same
 * protocol as the iPhone app. Each frame is [1 byte type][4 bytes big-endian length][payload]: 1 = JSON both ways,
 * 2 = this phone's microphone (float32 mono 48 kHz), 3 = the computer's sound (float32 stereo 48 kHz),
 * 4 = a piece of a file. The companion only executes; every decision is made here on the phone.
 */
class Companion {
    sealed interface State {
        data object Idle : State
        data object Connecting : State
        data class Connected(val name: String) : State
        data class Failed(val message: String) : State
    }

    companion object {
        const val PORT = 47831
        fun describe(code: String) = when (code) {
            "wrong_pin" -> "Wrong PIN. Check the PIN in the WiFi Talk window on the computer."
            "locked" -> "Too many wrong PINs. Wait a minute and try again."
            "unpaired" -> "This phone was unpaired on the computer. Pair again with the PIN."
            else -> code
        }
    }

    @Volatile var state: State = State.Idle
        private set
    @Volatile var virtualMicAvailable = false
        private set
    /** The computer is a Mac (its companion says so in the welcome): the screen then shows the Mac's keys. */
    @Volatile var isMac = false
        private set
    var onState: (State) -> Unit = {}
    var onSpeakerAudio: (ByteArray) -> Unit = {}
    @Volatile var onFileChunk: ((ByteArray) -> Unit)? = null

    private var socket: Socket? = null
    private var out: OutputStream? = null
    private val writeLock = Any()
    private val nextId = AtomicInteger(1)
    private val waiting = ConcurrentHashMap<Int, CompletableDeferred<JSONObject>>()
    @Volatile private var helloReply: CompletableDeferred<JSONObject>? = null

    val isConnected get() = state is State.Connected

    private fun set(s: State) { state = s; onState(s) }

    /** Connects and says hello with the saved token, or with the PIN shown on the computer. Returns the token to keep. */
    suspend fun connect(address: String, pin: String?, token: String?): String = withContext(Dispatchers.IO) {
        disconnect()
        set(State.Connecting)
        var host = address.trim()
        var port = PORT
        val colon = host.lastIndexOf(':')
        if (colon > 0) host.substring(colon + 1).toIntOrNull()?.let { port = it; host = host.substring(0, colon) }
        try {
            val s = Socket()
            s.tcpNoDelay = true
            s.keepAlive = true
            try {
                s.connect(InetSocketAddress(host, port), 8000)
            } catch (e: IOException) {
                throw CompanionError("The computer did not answer. Is WiFi Talk running there, on the same Wi-Fi?")
            }
            socket = s
            out = s.getOutputStream()
            val reply = CompletableDeferred<JSONObject>()
            helloReply = reply
            Thread({ readLoop(s) }, "companion-read").apply { isDaemon = true }.start()
            val hello = JSONObject()
            if (!token.isNullOrEmpty()) hello.put("token", token) else hello.put("pin", pin ?: "")
            sendJson(JSONObject().put("hello", hello))
            val msg = withTimeout(10_000) { reply.await() }
            msg.optString("error").takeIf { it.isNotEmpty() }?.let { throw CompanionError(describe(it)) }
            val welcome = msg.optJSONObject("welcome") ?: throw CompanionError("Unexpected answer from the computer")
            virtualMicAvailable = welcome.optBoolean("mic")
            isMac = welcome.optString("os") == "mac"
            set(State.Connected(welcome.optString("name", "PC")))
            welcome.getString("token")
        } catch (e: Exception) {
            closeSocket()
            val msg = e.message ?: "Could not connect"
            set(State.Failed(msg))
            throw if (e is CompanionError) e else CompanionError(msg)
        }
    }

    fun disconnect() {
        closeSocket()
        failAll("Disconnected")
        set(State.Idle)
    }

    /** Sends actions and waits for the computer's answer (and its clipboard text for "getclip"). */
    suspend fun run(actions: List<JSONObject>): JSONObject {
        if (!isConnected) throw CompanionError("Not connected to the computer")
        val id = nextId.getAndIncrement()
        val d = CompletableDeferred<JSONObject>()
        waiting[id] = d
        withContext(Dispatchers.IO) { sendJson(JSONObject().put("id", id).put("do", JSONArray(actions))) }
        val reply = withTimeout(30_000) { d.await() }
        if (reply.has("ok") && !reply.optBoolean("ok", true)) {
            throw CompanionError(reply.optString("error").ifEmpty { "The computer could not do that" })
        }
        return reply
    }

    /** Fire and forget, for mouse moves and scrolls: the computer answers only on failure. */
    fun send(actions: List<JSONObject>) {
        if (!isConnected) return
        val id = nextId.getAndIncrement()
        sendJson(JSONObject().put("id", id).put("q", true).put("do", JSONArray(actions)))
    }

    fun sendMicrophone(pcm: ByteArray) { if (isConnected) sendFrame(2, pcm) }

    fun sendFileChunk(data: ByteArray) {
        if (!isConnected) throw CompanionError("Not connected to the computer")
        sendFrame(4, data)
    }

    // private

    private fun sendJson(obj: JSONObject) = sendFrame(1, obj.toString().toByteArray(Charsets.UTF_8))

    private fun sendFrame(type: Int, payload: ByteArray) {
        val o = out ?: return
        val head = byteArrayOf(type.toByte(), (payload.size ushr 24).toByte(), (payload.size ushr 16).toByte(),
            (payload.size ushr 8).toByte(), payload.size.toByte())
        try {
            synchronized(writeLock) { o.write(head); o.write(payload); o.flush() }
        } catch (e: IOException) {
            lost(e.message ?: "Connection closed")
        }
    }

    private fun readLoop(s: Socket) {
        try {
            val input = DataInputStream(s.getInputStream().buffered())
            while (true) {
                val type = input.readUnsignedByte()
                val length = input.readInt()
                val body = ByteArray(length)
                input.readFully(body)
                handle(type, body)
            }
        } catch (e: IOException) {
            if (socket === s) lost(e.message ?: "Connection closed")
        }
    }

    private fun handle(type: Int, body: ByteArray) {
        when (type) {
            1 -> {
                val msg = runCatching { JSONObject(String(body, Charsets.UTF_8)) }.getOrNull() ?: return
                val hello = helloReply
                if (hello != null && (msg.has("welcome") || msg.has("error"))) {
                    helloReply = null
                    hello.complete(msg)
                } else if (msg.has("speaker")) {
                    // the computer always sends float32 stereo at 48 kHz
                } else if (msg.has("done")) {
                    waiting.remove(msg.optInt("done"))?.complete(msg)
                }
            }
            3 -> onSpeakerAudio(body)
            4 -> onFileChunk?.invoke(body)
        }
    }

    private fun lost(message: String) {
        if (socket == null) return
        closeSocket()
        failAll(message)
        set(State.Failed(message))
    }

    private fun closeSocket() {
        val s = socket
        socket = null
        out = null
        runCatching { s?.close() }
    }

    private fun failAll(message: String) {
        helloReply?.let { helloReply = null; it.completeExceptionally(CompanionError(message)) }
        val all = waiting.values.toList()
        waiting.clear()
        all.forEach { it.completeExceptionally(CompanionError(message)) }
    }
}

fun action(t: String, vararg pairs: Pair<String, Any?>): JSONObject =
    JSONObject().put("t", t).apply { pairs.forEach { (k, v) -> put(k, v) } }
