package com.ibnkabed.wifitalk

import android.Manifest
import android.graphics.Bitmap
import android.os.ParcelFileDescriptor
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipe
import androidx.compose.ui.geometry.Offset
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertTrue
import org.junit.FixMethodOrder
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters
import java.io.File
import java.net.Socket

/**
 * Presses every control of the app in the emulator against `tests/mock_companion.py`, which stands in for the
 * Windows companion and records each action it receives, then checks the record. The emulator reaches the
 * runner's own address as 10.0.2.2: the mock listens on 47831 (PIN 123456) and answers questions on 47832.
 * The tests run in name order; the first one pairs, and the pairing is kept for the rest.
 */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class AppUiTest {
    @get:Rule(order = 0) val mic: GrantPermissionRule = GrantPermissionRule.grant(Manifest.permission.RECORD_AUDIO)
    @get:Rule(order = 1) val rule = createAndroidComposeRule<MainActivity>()

    // the mock computer, over a plain socket (the app allows no cleartext HTTP)

    private fun http(method: String, path: String): String = Socket("10.0.2.2", 47832).use { s ->
        s.getOutputStream().write("$method $path HTTP/1.0\r\nHost: mock\r\nContent-Length: 0\r\n\r\n".toByteArray())
        s.getInputStream().readBytes().toString(Charsets.UTF_8).substringAfter("\r\n\r\n")
    }

    private fun actions(): List<JSONObject> = runCatching {
        val a = JSONArray(http("GET", "/log")); (0 until a.length()).map { a.getJSONObject(it) }
    }.getOrDefault(emptyList())

    private fun stats() = JSONObject(http("GET", "/stats"))
    private fun reset() { runCatching { http("POST", "/reset") } }
    private fun keys() = actions().filter { it.optString("t") == "keys" }.map { it.optString("k") }

    private fun waitForAction(what: String, timeout: Long = 10_000, match: (JSONObject) -> Boolean): JSONObject {
        val end = System.currentTimeMillis() + timeout
        while (System.currentTimeMillis() < end) {
            actions().firstOrNull(match)?.let { return it }
            Thread.sleep(400)
        }
        throw AssertionError("The computer never received: $what. It received: ${actions()}")
    }

    private fun shot(name: String) {
        rule.waitForIdle()
        Thread.sleep(500)
        val inst = InstrumentationRegistry.getInstrumentation()
        val bmp = inst.uiAutomation.takeScreenshot() ?: return
        val dir = File(inst.targetContext.getExternalFilesDir(null), "uitest").apply { mkdirs() }
        File(dir, "$name.png").outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    // Android's own "isn't responding" and "keeps stopping" windows

    private fun shell(command: String) {
        val fd = InstrumentationRegistry.getInstrumentation().uiAutomation.executeShellCommand(command)
        ParcelFileDescriptor.AutoCloseInputStream(fd).use { it.readBytes() }   // read to the end: the command is done
    }

    /** The button that puts away an error window Android shows about some app, or null when none is in front. */
    private fun systemErrorButton(): AccessibilityNodeInfo? {
        val root = InstrumentationRegistry.getInstrumentation().uiAutomation.rootInActiveWindow ?: return null
        return listOf("android:id/aerr_wait", "android:id/aerr_close")
            .firstNotNullOfOrNull { root.findAccessibilityNodeInfosByViewId(it).firstOrNull() }
    }

    /**
     * On a busy machine the emulator's home screen may stop answering, and Android then puts its window over the app.
     * The app loses the focus, and with it the right to read the clipboard, so the window is put away before each step.
     */
    private fun putAwaySystemErrors() {
        val end = System.currentTimeMillis() + 10_000
        while (System.currentTimeMillis() < end) {
            val button = systemErrorButton() ?: return
            button.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            Thread.sleep(500)
        }
        throw AssertionError("An Android error window stays over the app")
    }

    private fun tap(tag: String) {
        putAwaySystemErrors()
        rule.waitUntil(10_000) { rule.onAllNodes(hasTestTag(tag)).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithTag(tag).performClick()
        rule.waitForIdle()
        Thread.sleep(250)
    }

    private fun tapText(text: String) {
        putAwaySystemErrors()
        rule.waitUntil(10_000) { rule.onAllNodes(hasText(text)).fetchSemanticsNodes().isNotEmpty() }
        rule.onAllNodes(hasText(text))[0].performClick()
        rule.waitForIdle()
    }

    private fun connected() {
        putAwaySystemErrors()
        rule.waitUntil(20_000) { rule.onAllNodes(hasTestTag("up")).fetchSemanticsNodes().isNotEmpty() }
    }

    @Test fun test01_PairsWithTheComputer() {
        if (rule.onAllNodes(hasTestTag("connect")).fetchSemanticsNodes().isNotEmpty()) {
            for (tag in listOf("get-windows", "get-mac")) rule.onNodeWithTag(tag).performScrollTo().assertIsDisplayed()
            rule.onNodeWithTag("address").performScrollTo()
            shot("en-01-pair")
            rule.onNodeWithTag("address").performTextInput("10.0.2.2")
            rule.onNodeWithTag("pin").performTextInput("123456")
            shot("en-02-pair-filled")
            tap("connect")
        }
        connected()
        reset()
        tap("connection")
        waitForAction("a ping") { it.optString("t") == "ping" }
        shot("en-03-main")
    }

    @Test fun test02_ArrowKeys() {
        connected(); reset()
        for (k in listOf("up", "down", "left", "right")) tap(k)
        waitForAction("the right arrow") { it.optString("k") == "right" }
        assertTrue("keys: ${keys()}", keys() == listOf("up", "down", "left", "right"))
    }

    @Test fun test03_EscTabAndCtrl() {
        connected(); reset()
        tap("key-esc"); tap("key-tab"); tap("key-ctrl")
        shot("en-04-ctrl")
        rule.onNodeWithTag("textBox").performTextInput("c")
        waitForAction("Ctrl+C") { it.optString("k") == "ctrl+c" }
        assertTrue("Esc: ${keys()}", "escape" in keys())
        assertTrue("Tab: ${keys()}", "tab" in keys())
        tap("key-alt"); tap("key-tab")
        waitForAction("Alt+Tab") { it.optString("k") == "alt+tab" }
        tap("key-shift"); tap("left")
        waitForAction("Shift+Left") { it.optString("k") == "shift+left" }
    }

    @Test fun test04_TypingGoesStraightToTheComputer() {
        connected(); reset()
        rule.onNodeWithTag("textBox").performTextInput("Hello")
        waitForAction("the typed text") { actions().filter { a -> a.optString("t") == "text" }.joinToString("") { a -> a.optString("s") }.contains("Hello") }
        shot("en-05-typing")
    }

    @Test fun test05_Clipboard() {
        connected(); reset()
        tap("getFromPC")
        waitForAction("a clipboard request") { it.optString("t") == "getclip" }
        rule.waitUntil(10_000) { rule.onAllNodes(hasText("Copied the computer clipboard", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        shot("en-06-clipboard")
        tap("copyToPC")
        waitForAction("the phone's clipboard") { it.optString("t") == "clip" && it.optString("s") == "Text from the computer" }
    }

    @Test fun test06_TrackpadMovesAndClicks() {
        connected(); reset()
        rule.onNodeWithTag("trackpad").performTouchInput {
            swipe(Offset(width * 0.3f, height * 0.5f), Offset(width * 0.8f, height * 0.3f), 400)
        }
        waitForAction("a mouse move") { it.optString("t") == "move" }
        val dx = actions().filter { it.optString("t") == "move" }.sumOf { it.optDouble("dx") }
        assertTrue("the pointer should move right: $dx", dx > 0)
        rule.onNodeWithTag("trackpad").performClick()
        waitForAction("a click") { it.optString("t") == "click" }
    }

    private fun moved(): Pair<Double, Double> = actions().filter { it.optString("t") == "move" }
        .let { all -> all.sumOf { it.optDouble("dx") } to all.sumOf { it.optDouble("dy") } }

    /** A careful finger moves the pointer less than a fast one over the same distance, and a resting one hardly at all. */
    @Test fun test06b_TheTrackpadIsSteady() {
        connected(); reset()
        fun stroke(millis: Long): Double {
            reset()
            rule.onNodeWithTag("trackpad").performTouchInput {
                swipe(Offset(width * 0.3f, height * 0.5f), Offset(width * 0.6f, height * 0.5f), millis)
            }
            waitForAction("a mouse move") { it.optString("t") == "move" }
            Thread.sleep(800)
            val (dx, dy) = moved()
            assertTrue("a level stroke stays level: $dx, $dy", kotlin.math.abs(dy) < 1.0)
            return dx
        }
        val slow = stroke(3000); val fast = stroke(150)
        assertTrue("fast $fast against slow $slow", fast > slow * 2 && slow > 0)
        reset()
        rule.onNodeWithTag("trackpad").performTouchInput {
            down(center)
            repeat(60) { i -> moveBy(Offset(if (i % 2 == 0) 1f else -1f, 0f), 16) }
            up()
        }
        Thread.sleep(800)
        val (dx, _) = moved()
        assertTrue("a trembling finger stays in place: $dx", kotlin.math.abs(dx) < 1.0)
    }

    /** A tap, then the finger down again and sliding: the left button is held for the slide. */
    @Test fun test06c_TapThenSlideDrags() {
        connected(); reset()
        rule.onNodeWithTag("trackpad").performTouchInput {
            down(center); advanceEventTime(40); up()
            advanceEventTime(100)
            down(center)
            repeat(20) { moveBy(Offset(12f, 0f), 16) }
            up()
        }
        waitForAction("the button let go") { it.optString("t") == "up" }
        val kinds = actions().map { it.optString("t") }
        assertTrue("the order: $kinds", kinds.indexOf("click") < kinds.indexOf("down") && kinds.indexOf("down") < kinds.indexOf("move") && kinds.last() == "up")
    }

    @Test fun test07_RestartAsksThenRestarts() {
        connected(); reset()
        tap("restart")
        rule.waitUntil(5_000) { rule.onAllNodes(hasText("Restart the computer?")).fetchSemanticsNodes().isNotEmpty() }
        shot("en-07-restart")
        tapText("Restart")
        waitForAction("restart") { it.optString("t") == "power" && it.optString("s") == "restart" }
    }

    @Test fun test08_ShutDownAsksThenShutsDown() {
        connected(); reset()
        tap("shutdown")
        rule.waitUntil(5_000) { rule.onAllNodes(hasText("Shut down the computer?")).fetchSemanticsNodes().isNotEmpty() }
        tapText("Shut down")
        waitForAction("shut down") { it.optString("t") == "power" && it.optString("s") == "shutdown" }
    }

    @Test fun test09_ComputerSoundPlaysOnThePhone() {
        connected(); reset()
        tap("speaker")
        waitForAction("speaker on") { it.optString("t") == "speaker" && it.optBoolean("on") }
        Thread.sleep(4000)
        shot("en-08-speaker")
        assertTrue("the computer's sound should be streaming", stats().optLong("speaker_bytes") > 100_000)
        tap("speaker")
        waitForAction("speaker off") { it.optString("t") == "speaker" && it.has("on") && !it.optBoolean("on") }
    }

    @Test fun test10_PhoneAsTheComputersMicrophone() {
        connected(); reset()
        tap("mic")
        waitForAction("microphone on") { it.optString("t") == "mic" && it.optBoolean("on") }
        Thread.sleep(4000)
        shot("en-09-mic")
        assertTrue("the phone's microphone should be streaming", stats().optLong("mic_bytes") > 50_000)
        tap("mic")
        waitForAction("microphone off") { it.optString("t") == "mic" && it.has("on") && !it.optBoolean("on") }
    }

    @Test fun test11_SettingsShowNoAI() {
        connected()
        tap("settings")
        rule.waitUntil(5_000) { rule.onAllNodes(hasText("About")).fetchSemanticsNodes().isNotEmpty() }
        assertTrue(rule.onAllNodes(hasText("Built-in AI")).fetchSemanticsNodes().isEmpty())
        shot("en-10-settings")
        rule.onNodeWithTag("get-mac").performScrollTo().assertIsDisplayed()
        rule.onNodeWithTag("get-windows").assertIsDisplayed()
        shot("en-10b-settings-computer")
        rule.onNode(hasText("Report a problem or ask a question")).performScrollTo()
        assertTrue(Support.url, Support.url.startsWith("https://ibnkabed-support.pages.dev/?app=wifi-talk&v=${BuildConfig.VERSION_NAME}&os=android&lang=en"))
        shot("en-11-settings-support")
        tap("done")
    }

    @Test fun test13_AMacShowsItsOwnKeys() {
        connected()
        assertTrue("Windows has no Cmd key", rule.onAllNodes(hasTestTag("key-cmd")).fetchSemanticsNodes().isEmpty())
        http("POST", "/os/mac")
        try {
            http("POST", "/drop")   // the next action connects again, and the welcome now says it is a Mac
            Thread.sleep(1500)
            tap("connection")
            rule.waitUntil(10_000) { rule.onAllNodes(hasTestTag("key-cmd")).fetchSemanticsNodes().isNotEmpty() }
            reset()
            tap("key-cmd")
            shot("en-12-mac-keys")
            rule.onNodeWithTag("textBox").performTextInput("c")
            waitForAction("Cmd+C") { it.optString("k") == "cmd+c" }
            tap("key-cmd"); tap("key-tab")
            waitForAction("Cmd+Tab") { it.optString("k") == "cmd+tab" }
        } finally {
            http("POST", "/os/windows")
            http("POST", "/drop")
        }
    }

    @Test fun test12_FilesFromTheComputer() {
        connected(); reset()
        tap("files")
        rule.waitUntil(10_000) { rule.onAllNodes(hasText("hello.txt")).fetchSemanticsNodes().isNotEmpty() }
        shot("en-11-files")
        tapText("hello.txt")
        waitForAction("a file request") { it.optString("t") == "get" && it.optString("s") == "hello.txt" }
        Thread.sleep(2000)
    }

    @Test fun test14_AnAndroidErrorWindowDoesNotStopTheClipboard() {
        connected(); reset()
        shell("settings put secure anr_show_background 1")
        shell("settings put global show_first_crash_dialog 1")
        try {
            shell("am crash com.android.launcher3")
            rule.waitUntil(20_000) { systemErrorButton() != null }
            shot("en-13-system-error")
            tap("getFromPC")
            waitForAction("a clipboard request") { it.optString("t") == "getclip" }
            rule.waitUntil(10_000) { rule.onAllNodes(hasText("Copied the computer clipboard", substring = true)).fetchSemanticsNodes().isNotEmpty() }
            tap("copyToPC")
            waitForAction("the phone's clipboard") { it.optString("t") == "clip" && it.optString("s") == "Text from the computer" }
        } finally {
            shell("settings delete secure anr_show_background")
            shell("settings delete global show_first_crash_dialog")
        }
    }
}
