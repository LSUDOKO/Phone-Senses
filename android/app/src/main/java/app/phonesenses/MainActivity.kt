package app.phonesenses

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.mutableStateOf
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch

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
        reportStatus()
    }

    /** Once a day: which optional protections are on (pilot metrics; flags only, no content). */
    private fun reportStatus() {
        val store = Store(this)
        val today = java.time.LocalDate.now().toString()
        if (!store.consented || store.deviceId == null || store.prefs.getString("status_day", "") == today) return
        val roles = getSystemService(android.app.role.RoleManager::class.java)
        val body = org.json.JSONObject()
            .put("auto_protect", AutoProtect.on(this))
            .put("call_warnings", roles.isRoleHeld(android.app.role.RoleManager.ROLE_CALL_SCREENING) && Watch.canNotify(this))
            .put("payment_warnings", Watch.hasUsageAccess(this) && Watch.canNotify(this))
        lifecycleScope.launch {
            if (runCatching { Api(store).post("/v1/status", body) }.isSuccess) store.prefs.edit().putString("status_day", today).apply()
        }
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
