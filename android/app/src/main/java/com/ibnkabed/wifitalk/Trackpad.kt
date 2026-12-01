package com.ibnkabed.wifitalk

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.hypot
import kotlin.math.min

/**
 * The trackpad: one finger moves the pointer (faster strokes go further), a tap clicks, two fingers scroll,
 * and a two-finger tap is a right-click. Movement is in density-independent points, as on the iPhone.
 */
@Composable
fun Trackpad(model: AppModel, modifier: Modifier = Modifier) {
    val density = LocalDensity.current.density
    Box(
        modifier
            .background(Color(0xFF0A111C), RoundedCornerShape(14.dp))
            .border(1.dp, Color.White.copy(alpha = 0.08f), RoundedCornerShape(14.dp))
            .testTag("trackpad")
            .pointerInput(Unit) {
                awaitPointerEventScope {
                    while (true) {
                        // a new stroke starts with the first finger down
                        var event = awaitPointerEvent()
                        if (event.changes.none { it.pressed }) continue
                        val start = System.currentTimeMillis()
                        var maxFingers = 1
                        var travelled = 0f
                        var lastTime = start
                        while (true) {
                            event = awaitPointerEvent()
                            val down = event.changes.filter { it.pressed }
                            maxFingers = maxOf(maxFingers, down.size)
                            if (down.isEmpty()) break
                            val delta = down.fold(Offset.Zero) { acc, c -> acc + c.positionChange() } / down.size.toFloat()
                            val dx = delta.x / density
                            val dy = delta.y / density
                            travelled += hypot(dx, dy)
                            val now = System.currentTimeMillis()
                            val dt = maxOf(1L, now - lastTime) / 1000f
                            lastTime = now
                            if (dx == 0f && dy == 0f) continue
                            if (down.size >= 2) {
                                // natural direction, in wheel notches: the content follows the fingers
                                model.scroll(-dx / 38.0, dy / 38.0)
                            } else {
                                // gain from 0.75 when slow to 5.2 when fast, with the knee near 260 points a second
                                val speed = hypot(dx, dy) / dt
                                val gain = 0.75 + (5.2 - 0.75) * min(1.0, (speed / 260.0) * (speed / 260.0))
                                model.move(dx * gain, dy * gain)
                            }
                            down.forEach { it.consume() }
                        }
                        val quick = System.currentTimeMillis() - start < 250 && travelled < 10
                        if (quick) model.click(if (maxFingers >= 2) "right" else "left")
                    }
                }
            }
    ) {
        Text("Slide to move · tap = click · two fingers = scroll and right-click", Modifier.align(Alignment.Center).padding(16.dp),
            color = Color.White.copy(alpha = 0.28f), fontSize = 11.sp, textAlign = TextAlign.Center)
    }
}
