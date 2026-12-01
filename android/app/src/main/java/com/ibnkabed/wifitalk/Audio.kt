package com.ibnkabed.wifitalk

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The phone as the computer's microphone: float32 mono 48 kHz in 20 ms pieces, recorded with the voice
 * communication source so the system's echo canceller and noise suppressor clean it, as the iPhone's voice
 * processing does.
 */
class MicStreamer(private val send: (ByteArray) -> Unit) {
    private var record: AudioRecord? = null
    private var thread: Thread? = null
    @Volatile private var running = false

    val isRunning get() = running

    @SuppressLint("MissingPermission")
    fun start() {
        if (running) return
        val rate = 48_000
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_FLOAT)
        val r = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, rate, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_FLOAT, maxOf(min, rate / 5 * 4))
        if (r.state != AudioRecord.STATE_INITIALIZED) { r.release(); throw CompanionError("The microphone could not start") }
        if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(r.audioSessionId)?.enabled = true
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(r.audioSessionId)?.enabled = true
        record = r
        running = true
        r.startRecording()
        thread = Thread({
            val samples = FloatArray(rate / 50)
            val bytes = ByteBuffer.allocate(samples.size * 4).order(ByteOrder.LITTLE_ENDIAN)
            while (running) {
                val n = r.read(samples, 0, samples.size, AudioRecord.READ_BLOCKING)
                if (n <= 0) continue
                bytes.clear()
                for (i in 0 until n) bytes.putFloat(samples[i])
                send(bytes.array().copyOf(n * 4))
            }
        }, "mic").apply { isDaemon = true; start() }
    }

    fun stop() {
        running = false
        thread?.join(500)
        thread = null
        record?.let { runCatching { it.stop() }; it.release() }
        record = null
    }
}

/** The computer's sound on the phone: float32 stereo 48 kHz as it arrives, played with a small cushion. */
class SpeakerStreamer {
    private var track: AudioTrack? = null
    @Volatile private var running = false
    val isRunning get() = running

    fun start() {
        if (running) return
        val rate = 48_000
        val min = AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_FLOAT)
        track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(rate).setEncoding(AudioFormat.ENCODING_PCM_FLOAT)
                .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
            .setBufferSizeInBytes(maxOf(min, rate * 8 / 5))
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
            .also { it.play() }
        running = true
    }

    /** One piece of the computer's sound (little-endian float32 pairs); dropped when the buffer is full. */
    fun push(data: ByteArray) {
        val t = track ?: return
        if (!running) return
        val floats = FloatArray(data.size / 4)
        ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer().get(floats)
        t.write(floats, 0, floats.size, AudioTrack.WRITE_NON_BLOCKING)
    }

    fun stop() {
        running = false
        track?.let { runCatching { it.stop() }; it.release() }
        track = null
    }
}
