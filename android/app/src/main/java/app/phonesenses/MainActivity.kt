package app.phonesenses

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.mutableStateOf

class MainActivity : ComponentActivity() {
    private val incoming = mutableStateOf<Incoming?>(null)
    private lateinit var speaker: Speaker

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        Notify.channels(this)
        speaker = Speaker(this)
        val store = Store(this)
        val api = Api(store)
        if (savedInstanceState == null) incoming.value = read(intent)
        setContent { App(store, api, speaker, incoming.value) { finish() } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        incoming.value = read(intent)
    }

    override fun onResume() {
        super.onResume()
        Watch.startWatching(this)          // a window opened by a call while we could not start: start it now
    }

    override fun onDestroy() {
        speaker.close()
        super.onDestroy()
    }

    private fun read(intent: Intent?): Incoming? {
        intent ?: return null
        intent.getStringExtra("open")?.let { return Incoming(open = it) }
        if (intent.action != Intent.ACTION_SEND) return null
        val image = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        else @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_STREAM)
        val text = intent.getStringExtra(Intent.EXTRA_TEXT)
        return if (image != null || text != null) Incoming(text = text, image = image) else null
    }
}
