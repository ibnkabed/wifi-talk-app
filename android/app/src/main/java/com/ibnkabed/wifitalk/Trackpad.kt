package com.ibnkabed.wifitalk

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.hypot

/**
 * Smooths the finger's path and reads its speed, as on the iPhone (Trackpad.swift, where every number is explained).
 * The speed is a plain difference across about a tenth of a second, and each axis is smoothed by its own speed.
 */
private class PointerFilter {
    private var x = 0.0
    private var y = 0.0
    private val trail = ArrayDeque<Triple<Long, Double, Double>>()   // milliseconds, then the raw place
    var velocityX = 0.0; private set
    var velocityY = 0.0; private set
    val speed get() = hypot(velocityX, velocityY)

    /** Starts over at a known point: a stroke begins, or a finger lands or leaves. */
    fun reset(px: Double, py: Double, now: Long) {
        x = px; y = py; velocityX = 0.0; velocityY = 0.0
        trail.clear(); trail.add(Triple(now, px, py))
    }

    fun filter(px: Double, py: Double, now: Long, rate: Double): Pair<Double, Double> {
        trail.add(Triple(now, px, py))
        while (trail.size > 2 && now - trail.first().first > 110) trail.removeFirst()
        val (since, fromX, fromY) = trail.first()
        val span = (now - since) / 1000.0
        if (span > 0) { velocityX = (px - fromX) / span; velocityY = (py - fromY) / span }
        x += alpha(velocityX, rate) * (px - x)
        y += alpha(velocityY, rate) * (py - y)
        return x to y
    }

    private fun alpha(velocity: Double, rate: Double) = 1 / (1 + rate / (2 * PI * (0.9 + 0.16 * abs(velocity))))
}

/** What the fingers do on the pad, in density-independent points: the twin of the iPhone's TrackpadUIView. */
private class TrackpadStroke(private val model: AppModel) {
    private val filter = PointerFilter()
    private var fingers = emptySet<Long>()
    private var lastX = 0.0
    private var lastY = 0.0
    private var lastTime = 0L
    private var startedAt = 0L
    private var travelled = 0.0
    private var most = 0
    private var dragging = false
    private var tapAt = -10_000L
    private var tapX = 0.0
    private var tapY = 0.0
    // what is too small to send is kept for the next packet, across a lift of the finger too
    private var moveX = 0.0
    private var moveY = 0.0
    private var scrollX = 0.0
    private var scrollY = 0.0

    /** The fingers now on the pad with their centre, at a time in milliseconds. */
    fun touches(down: Set<Long>, x: Double, y: Double, now: Long) {
        when {
            down.isEmpty() -> { if (fingers.isNotEmpty()) finish(now, false); fingers = down }
            down != fingers -> {
                if (fingers.isEmpty()) {
                    startedAt = now; travelled = 0.0; most = 0
                    if (now - tapAt < 350 && hypot(x - tapX, y - tapY) < 44) { dragging = true; model.button("left", true) }
                }
                fingers = down
                most = maxOf(most, down.size)
                // a finger that lands or leaves moves the centre by itself: the pointer must not follow that
                filter.reset(x, y, now); lastX = x; lastY = y; lastTime = now
            }
            else -> moved(x, y, now)
        }
    }

    /** The pad went away under the finger: a held button is let go, and nothing is clicked. */
    fun cancel(now: Long) { if (fingers.isNotEmpty()) finish(now, true); fingers = emptySet() }

    private fun moved(x: Double, y: Double, now: Long) {
        val elapsed = ((now - lastTime) / 1000.0).coerceIn(1.0 / 240, 1.0 / 20)
        lastTime = now
        val (toX, toY) = filter.filter(x, y, now, 1 / elapsed)
        val dx = toX - lastX; val dy = toY - lastY
        lastX = toX; lastY = toY
        travelled += hypot(dx, dy)
        if (dx == 0.0 && dy == 0.0) return
        val weightX = weight(filter.velocityX); val weightY = weight(filter.velocityY)
        if (fingers.size >= 2) {
            // natural direction, in wheel notches: the content follows the fingers
            scrollX -= dx * weightX / 38; scrollY += dy * weightY / 38
            if (hypot(scrollX, scrollY) >= 0.04) { model.scroll(scrollX, scrollY); scrollX = 0.0; scrollY = 0.0 }
            return
        }
        // gain from 0.75 when slow to 5.2 when fast, halfway near 260 points a second
        val squared = filter.speed * filter.speed
        val gain = 0.75 + (5.2 - 0.75) * squared / (squared + 260.0 * 260.0)
        moveX += dx * gain * weightX; moveY += dy * gain * weightY
        if (hypot(moveX, moveY) >= 0.2) { model.move(moveX, moveY); moveX = 0.0; moveY = 0.0 }
    }

    /** How much of an axis's movement is meant: close to none at the speed of a hand's own tremble. */
    private fun weight(velocity: Double) = velocity * velocity / (velocity * velocity + 81)

    private fun finish(now: Long, cancelled: Boolean) {
        if (dragging) { dragging = false; model.button("left", false) }
        else if (!cancelled && travelled < 12 && now - startedAt < 350) {
            if (most >= 2) model.click("right")
            else { model.click("left"); tapAt = now; tapX = lastX; tapY = lastY }
        }
    }
}

/**
 * The trackpad: one finger moves the pointer (faster strokes go further), a tap clicks, a tap followed by a slide
 * drags, two fingers scroll, and a two-finger tap is a right-click.
 */
@Composable
fun Trackpad(model: AppModel, modifier: Modifier = Modifier) {
    val density = LocalDensity.current.density.toDouble()
    val stroke = remember(model) { TrackpadStroke(model) }
    Box(
        modifier
            .background(Color(0xFF0A111C), RoundedCornerShape(14.dp))
            .border(1.dp, Color.White.copy(alpha = 0.08f), RoundedCornerShape(14.dp))
            .testTag("trackpad")
            .pointerInput(density) {
                try {
                    awaitPointerEventScope {
                        while (true) {
                            val event = awaitPointerEvent()
                            val down = event.changes.filter { it.pressed }
                            val n = maxOf(1, down.size)
                            stroke.touches(down.map { it.id.value }.toSet(), down.sumOf { it.position.x.toDouble() } / n / density,
                                down.sumOf { it.position.y.toDouble() } / n / density, event.changes.maxOf { it.uptimeMillis })
                            event.changes.forEach { it.consume() }
                        }
                    }
                } finally { stroke.cancel(SystemClock.uptimeMillis()) }
            }
    ) {
        Text("Slide to move · tap = click · two fingers = scroll and right-click", Modifier.align(Alignment.Center).padding(16.dp),
            color = Color.White.copy(alpha = 0.28f), fontSize = 11.sp, textAlign = TextAlign.Center)
    }
}
