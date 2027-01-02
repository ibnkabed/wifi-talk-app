package com.ibnkabed.wifitalk

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag

/**
 * Where the computer's part of WiFi Talk is found. The addresses are fixed: the page behind them sends each
 * computer to the right place.
 */
object ComputerApp {
    const val WINDOWS = "https://wifi-talk.pages.dev/get/windows"
    const val MAC = "https://wifi-talk.pages.dev/get/mac"

    /** A phone without a browser stays where it is. */
    fun open(context: Context, url: String) {
        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }

    fun send(context: Context, url: String) {
        val text = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, url)
        runCatching { context.startActivity(Intent.createChooser(text, null)) }
    }
}

/** The user's choice of computer: each row opens its page or sends its address to the computer. */
@Composable
fun ComputerAppRows() {
    val context = LocalContext.current
    Column {
        for ((title, url, tag) in listOf(Triple("WiFi Talk for Windows", ComputerApp.WINDOWS, "get-windows"),
                Triple("WiFi Talk for Mac", ComputerApp.MAC, "get-mac"))) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                TextButton({ ComputerApp.open(context, url) }, Modifier.weight(1f).testTag(tag)) { Text(title, Modifier.fillMaxWidth()) }
                IconButton({ ComputerApp.send(context, url) }) { Icon(Icons.Filled.Share, "Send the $title link") }
            }
        }
    }
}
