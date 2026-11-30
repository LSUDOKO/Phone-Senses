package app.phonesenses

import android.app.AppOpsManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.Process
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat

/** The watch window: after a risk trigger (a call from a number not in contacts, or a risky check), and
 *  only for [Store.watchMinutes], warn the user if they open a payment app. Pure rules here; the
 *  service below does the watching. */
object Watch {
    const val DEFAULT_MINUTES = 30
    val CHOICES = listOf(15, 30, 60)
    val PAYMENT_APPS = setOf(
        "com.phonepe.app", "com.google.android.apps.nbu.paisa.user", "net.one97.paytm", "in.org.npci.upiapp",
        "com.dreamplug.androidapp", "com.mobikwik_new", "in.amazon.mShop.android.shopping", "com.sbi.upi",
        "com.csam.icici.bank.imobile", "com.snapwork.hdfc", "com.axis.mobile", "com.msf.kbank.mobile",
    )

    fun isPaymentApp(pkg: String?) = pkg != null &&
        (pkg in PAYMENT_APPS || (BuildConfig.DEBUG && pkg == BuildConfig.TEST_PAYMENT_APP))

    /** Start (or extend) the window. Returns its end, epoch millis. */
    fun start(store: Store, trigger: String, nowMs: Long = System.currentTimeMillis()): Long {
        val until = nowMs + store.watchMinutes * 60_000L
        store.prefs.edit().putLong("watch_until", maxOf(until, store.prefs.getLong("watch_until", 0)))
            .putString("watch_trigger", trigger).putBoolean("watch_warned", false).apply()
        return until
    }

    fun active(store: Store, nowMs: Long = System.currentTimeMillis()) = nowMs < store.prefs.getLong("watch_until", 0)
    fun lastTrigger(store: Store): String = store.prefs.getString("watch_trigger", "") ?: ""

    fun hasUsageAccess(context: Context): Boolean {
        val ops = context.getSystemService(AppOpsManager::class.java)
        return ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName) ==
            AppOpsManager.MODE_ALLOWED
    }

    fun canNotify(context: Context) = Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(context, android.Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    /** Open a watch window and, when the user allowed it, start watching. Safe from a background service:
     *  if Android refuses to start the service there, the call warning still shows. */
    fun trigger(context: Context, trigger: String) {
        val store = Store(context)
        start(store, trigger)
        if (!hasUsageAccess(context) || !canNotify(context)) return
        startWatching(context)
    }

    /** Start watching if a window is open and the person allowed it. Works whenever the app is on screen. */
    fun startWatching(context: Context) {
        if (!active(Store(context)) || !hasUsageAccess(context) || !canNotify(context)) return
        try {
            ContextCompat.startForegroundService(context, Intent(context, WatchService::class.java))
        } catch (e: Exception) {   // ForegroundServiceStartNotAllowedException and friends
            android.util.Log.w("PhoneSenses", "watch window not started: ${e.javaClass.simpleName}")
        }
    }
}

object Notify {
    const val WARNINGS = "warnings"
    const val WATCHING = "watching"

    fun channels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(WARNINGS, "Scam warnings", NotificationManager.IMPORTANCE_HIGH))
        nm.createNotificationChannel(NotificationChannel(WATCHING, "Looking out for payment apps", NotificationManager.IMPORTANCE_LOW))
    }

    fun openApp(context: Context, screen: String): PendingIntent = PendingIntent.getActivity(
        context, screen.hashCode(),
        Intent(context, MainActivity::class.java).putExtra("open", screen).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** A heads-up notification (high-importance channel). No full-screen intent, no overlay. [watchAction]: a
     *  button that starts the watch window. Android 12+ refuses to start it from the call-screening hook in
     *  the background, but allows it when the person taps a notification. */
    fun warn(context: Context, id: Int, title: String, text: String, screen: String, watchAction: String? = null) {
        if (!Watch.canNotify(context)) return
        channels(context)
        val n = NotificationCompat.Builder(context, WARNINGS)
            .setSmallIcon(R.drawable.ic_shield).setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_STATUS)
            .setContentIntent(openApp(context, screen)).setAutoCancel(true)
            .apply {
                if (watchAction != null) addAction(R.drawable.ic_shield, watchAction, PendingIntent.getForegroundService(
                    context, 7, Intent(context, WatchService::class.java), PendingIntent.FLAG_IMMUTABLE))
            }.build()
        context.getSystemService(NotificationManager::class.java).notify(id, n)
    }
}

/** Foreground service of type specialUse that lives only for the watch window, then stops itself. */
class WatchService : Service() {
    private val handler = Handler(Looper.getMainLooper())
    private var lastQuery = 0L
    private lateinit var store: Store

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        store = Store(this)
        Notify.channels(this)
        val lang = store.lang.ifEmpty { "en" }
        val note: Notification = NotificationCompat.Builder(this, Notify.WATCHING)
            .setSmallIcon(R.drawable.ic_shield).setContentTitle("Phone Senses")
            .setContentText(Strings.t(lang, "watching", "n" to store.watchMinutes))
            .setContentIntent(Notify.openApp(this, "pause")).setOngoing(true).build()
        ServiceCompat.startForeground(this, 1, note,
            if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        lastQuery = System.currentTimeMillis() - 5_000
        handler.removeCallbacksAndMessages(null)
        handler.post(::tick)
        return START_NOT_STICKY
    }

    private fun tick() {
        val now = System.currentTimeMillis()
        if (!Watch.active(store, now) || !Watch.hasUsageAccess(this)) {
            stopSelf()
            return
        }
        val events = getSystemService(UsageStatsManager::class.java).queryEvents(lastQuery, now)
        lastQuery = now
        val e = UsageEvents.Event()
        while (events.hasNextEvent()) {
            events.getNextEvent(e)
            if (e.eventType == UsageEvents.Event.ACTIVITY_RESUMED && Watch.isPaymentApp(e.packageName) &&
                !store.prefs.getBoolean("watch_warned", false)) {
                store.prefs.edit().putBoolean("watch_warned", true).apply()
                val lang = store.lang.ifEmpty { "en" }
                Notify.warn(this, 2, Strings.t(lang, "upi_title"), Strings.t(lang, "upi_text"), "pause")
            }
        }
        handler.postDelayed(::tick, 1_500)
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }
}
