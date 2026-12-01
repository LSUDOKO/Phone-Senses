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
 *  only for [Store.watchMinutes], warn the user if they open a payment app. */
object Watch {
    const val DEFAULT_MINUTES = 30
    val CHOICES = listOf(15, 30, 60)

    /** Package names confirmed on the Play Store listings. */
    val PAYMENT_APPS = setOf(
        "com.phonepe.app",                          // PhonePe
        "com.google.android.apps.nbu.paisa.user",   // Google Pay
        "net.one97.paytm",                          // Paytm
        "in.org.npci.upiapp",                       // BHIM
    )

    /** VERIFY BEFORE RELEASE: written from memory, not yet checked against the Play Store. A wrong name never
     *  matches (no false warning), it only misses that app. Listed in VERIFY_BEFORE_RELEASE.md. */
    val UNVERIFIED_PAYMENT_APPS = setOf(
        "com.dreamplug.androidapp",                 // CRED
        "com.mobikwik_new",                         // MobiKwik
        "in.amazon.mShop.android.shopping",         // Amazon (Amazon Pay)
        "com.sbi.lotusintouch",                     // SBI YONO
        "com.sbi.upi",                              // SBI Pay
        "com.csam.icici.bank.imobile",              // ICICI iMobile
        "com.snapwork.hdfc",                        // HDFC Bank MobileBanking
        "com.axis.mobile",                          // Axis Mobile
        "com.msf.kbank.mobile",                     // Kotak
    )

    fun isPaymentApp(pkg: String?) = pkg != null && (pkg in PAYMENT_APPS || pkg in UNVERIFIED_PAYMENT_APPS ||
        (BuildConfig.DEBUG && pkg == BuildConfig.TEST_PAYMENT_APP))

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

    /** Open a watch window and start watching. Returns how: "listener" (Protect me automatically is on, works
     *  from the background), "service" (the foreground service started), or "tap" (Android refused a
     *  background start: the warning's button or opening the app starts it). Never throws. */
    fun trigger(context: Context, trigger: String): String {
        val store = Store(context)
        start(store, trigger)
        if (!hasUsageAccess(context) || !canNotify(context)) return "off"
        AutoProtect.listener(context, store)?.let { it.watch(); return "listener" }
        return if (startWatching(context)) "service" else "tap"
    }

    /** Start the foreground service if a window is open. Allowed whenever the app is on screen. */
    fun startWatching(context: Context): Boolean {
        if (!active(Store(context)) || !hasUsageAccess(context) || !canNotify(context)) return false
        return try {
            ContextCompat.startForegroundService(context, Intent(context, WatchService::class.java))
            true
        } catch (e: Exception) {   // ForegroundServiceStartNotAllowedException and friends
            android.util.Log.w("PhoneSenses", "watch window not started: ${e.javaClass.simpleName}")
            false
        }
    }
}

/** Reads usage events every 1.5 s while the window is open and warns once if a payment app comes to the
 *  front. Runs in [WatchService] or, with Protect me automatically on, in [CallWatchListener]. */
class PaymentWatcher(private val context: Context, private val onEnd: () -> Unit) {
    private val handler = Handler(Looper.getMainLooper())
    private val store = Store(context)
    private var lastQuery = 0L
    var running = false
        private set

    fun start() {
        lastQuery = System.currentTimeMillis() - 5_000
        handler.removeCallbacksAndMessages(null)
        running = true
        handler.post(::tick)
    }

    fun stop() {
        handler.removeCallbacksAndMessages(null)
        running = false
    }

    private fun tick() {
        val now = System.currentTimeMillis()
        if (!Watch.active(store, now) || !Watch.hasUsageAccess(context)) {
            stop()
            onEnd()
            return
        }
        val events = context.getSystemService(UsageStatsManager::class.java).queryEvents(lastQuery, now)
        lastQuery = now
        val e = UsageEvents.Event()
        while (events.hasNextEvent()) {
            events.getNextEvent(e)
            if (e.eventType == UsageEvents.Event.ACTIVITY_RESUMED && Watch.isPaymentApp(e.packageName) &&
                !store.prefs.getBoolean("watch_warned", false)) {
                store.prefs.edit().putBoolean("watch_warned", true).apply()
                val lang = store.lang.ifEmpty { "en" }
                Notify.warn(context, 2, Strings.t(lang, "upi_title"), Strings.t(lang, "upi_text"), "pause")
            }
        }
        handler.postDelayed(::tick, 1_500)
    }
}

object Notify {
    const val WARNINGS = "warnings"
    const val WATCHING = "watching"
    const val WATCHING_ID = 1

    fun channels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(WARNINGS, "Scam warnings", NotificationManager.IMPORTANCE_HIGH))
        nm.createNotificationChannel(NotificationChannel(WATCHING, "Looking out for payment apps", NotificationManager.IMPORTANCE_LOW))
    }

    fun openApp(context: Context, screen: String): PendingIntent = PendingIntent.getActivity(
        context, screen.hashCode(),
        Intent(context, MainActivity::class.java).putExtra("open", screen).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** The visible "looking out for payment apps" note: watching is never silent. */
    fun watching(context: Context): Notification {
        channels(context)
        val store = Store(context)
        return NotificationCompat.Builder(context, WATCHING)
            .setSmallIcon(R.drawable.ic_mark).setContentTitle("Phone Senses")
            .setContentText(Strings.t(store.lang.ifEmpty { "en" }, "watching", "n" to store.watchMinutes))
            .setContentIntent(openApp(context, "pause")).setOngoing(true).build()
    }

    /** A heads-up notification (high-importance channel). No full-screen intent, no overlay. [watchAction]: a
     *  button that starts the watch window. Android 12+ refuses to start it from the call-screening hook in
     *  the background, but allows it when the person taps a notification. */
    fun warn(context: Context, id: Int, title: String, text: String, screen: String, watchAction: String? = null) {
        if (!Watch.canNotify(context)) return
        channels(context)
        val n = NotificationCompat.Builder(context, WARNINGS)
            .setSmallIcon(R.drawable.ic_mark).setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_STATUS)
            .setContentIntent(openApp(context, screen)).setAutoCancel(true)
            .apply {
                if (watchAction != null) addAction(R.drawable.ic_mark, watchAction, PendingIntent.getForegroundService(
                    context, 7, Intent(context, WatchService::class.java), PendingIntent.FLAG_IMMUTABLE))
            }.build()
        context.getSystemService(NotificationManager::class.java).notify(id, n)
    }
}

/** Foreground service of type specialUse that lives only for the watch window, then stops itself. Used when
 *  Protect me automatically is off: started by the app on screen or by the warning's button. */
class WatchService : Service() {
    private var watcher: PaymentWatcher? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ServiceCompat.startForeground(this, Notify.WATCHING_ID, Notify.watching(this),
            if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        watcher?.stop()
        watcher = PaymentWatcher(this) { stopSelf() }.also { it.start() }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        watcher?.stop()
        super.onDestroy()
    }
}
