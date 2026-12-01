package app.phonesenses

import android.app.Notification
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log

/** "Protect me automatically after calls": optional, off by default. With notification access, Android keeps
 *  [CallWatchListener] connected, so the watch window can start from the background after an unknown call
 *  (SIM, via [CallGuard]) and after an incoming WhatsApp or other app call from a number that isn't saved.
 *  Without it, everything falls back to tap-to-start. */
object AutoProtect {
    /** Asked of NotificationManager directly: the settings-based list lags behind grants and revokes. */
    fun accessGranted(context: Context) = context.getSystemService(NotificationManager::class.java)
        .isNotificationListenerAccessGranted(ComponentName(context, CallWatchListener::class.java))

    /** The connected listener, when the person turned the setting on and access is granted right now. Android's
     *  own list decides: a revoked listener is not always told it was disconnected (seen on API 35). */
    fun listener(context: Context, store: Store): CallWatchListener? =
        if (store.autoProtect && accessGranted(context)) CallWatchListener.connected else null

    fun on(context: Context) = Store(context).autoProtect && accessGranted(context)

    fun settingsIntent(context: Context): Intent {
        val component = ComponentName(context, CallWatchListener::class.java).flattenToString()
        return if (Build.VERSION.SDK_INT >= 30) Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
            .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME, component)
        else Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS")
    }
}

/** Calls inside WhatsApp, Telegram, Signal and others never reach the SIM call screening; their call
 *  notifications do. Apps show a saved contact's name and an unsaved caller's number. */
object VoipCalls {
    val APPS = mapOf(
        "com.whatsapp" to "WhatsApp", "com.whatsapp.w4b" to "WhatsApp Business", "org.telegram.messenger" to "Telegram",
        "org.thoughtcrime.securesms" to "Signal", "com.skype.raider" to "Skype", "us.zoom.videomeetings" to "Zoom",
        "com.google.android.apps.tachyon" to "Google Meet", "com.microsoft.teams" to "Teams",
        "com.imo.android.imoim" to "imo", "com.viber.voip" to "Viber",
    )
    private val CALL_CATEGORIES = setOf(Notification.CATEGORY_CALL, "missed_call")   // CATEGORY_MISSED_CALL (API 30)
    private val NUMBERISH = Regex("\\+?\\d[\\d\\s\\-()]{6,}\\d")

    /** Only call notifications are looked at: for anything else (messages included) the title is never read. */
    fun isCall(pkg: String, category: String?) = pkg in APPS && category in CALL_CATEGORIES

    /** An app call from a number, not a saved name. */
    fun isUnknownCall(pkg: String, category: String?, title: String?): Boolean =
        isCall(pkg, category) && NUMBERISH.containsMatchIn(title.orEmpty())
}

/** Bound by Android while notification access is granted. Ignores every notification except app calls, keeps
 *  nothing, sends nothing. Also hosts the payment watcher, so it runs without a background service start. */
class CallWatchListener : NotificationListenerService() {
    private var watcher: PaymentWatcher? = null

    override fun onListenerConnected() {
        connected = this
        Log.i("PhoneSenses", "auto-protect listener connected")
    }

    override fun onListenerDisconnected() {
        stopWatching()
        connected = null
    }

    override fun onDestroy() {
        stopWatching()
        if (connected === this) connected = null
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val category = sbn.notification?.category
        if (!VoipCalls.isCall(sbn.packageName, category)) return           // not a call: not even the title is read
        val title = sbn.notification.extras?.getCharSequence(Notification.EXTRA_TITLE)?.toString()
        onAppCall(this, sbn.packageName, category, title)
    }

    /** Starts (or keeps) the payment watcher here, with the visible "looking out" note. */
    fun watch() {
        if (watcher?.running == true) return
        Notify.channels(this)
        getSystemService(NotificationManager::class.java).notify(Notify.WATCHING_ID, Notify.watching(this))
        watcher = PaymentWatcher(this) { stopWatching() }.also { it.start() }
        Log.i("PhoneSenses", "watch window started by the auto-protect listener")
    }

    private fun stopWatching() {
        watcher?.stop()
        watcher = null
        getSystemService(NotificationManager::class.java)?.cancel(Notify.WATCHING_ID)
    }

    companion object {
        @Volatile
        var connected: CallWatchListener? = null
            private set

        /** An app call: an unknown number starts the watch window and warns like a SIM call. */
        fun onAppCall(context: Context, pkg: String, category: String?, title: String?): Boolean {
            val store = Store(context)
            if (!store.autoProtect || !VoipCalls.isUnknownCall(pkg, category, title)) return false
            val lang = store.lang.ifEmpty { "en" }
            Notify.warn(context, 3, Strings.t(lang, "call_title"), Strings.t(lang, "call_text"), "pause")
            Watch.trigger(context, "call")
            return true
        }
    }
}
