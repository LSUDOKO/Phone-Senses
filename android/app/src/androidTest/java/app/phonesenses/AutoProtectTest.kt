package app.phonesenses

import android.app.NotificationManager
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AutoProtectTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val store = Store(context)
    private val pkg = context.packageName
    private val listener = "$pkg/$pkg.CallWatchListener"

    /** Runs a shell command and waits for it: the command is asynchronous until its output is read. */
    private fun shell(cmd: String) = android.os.ParcelFileDescriptor.AutoCloseInputStream(
        instrumentation.uiAutomation.executeShellCommand(cmd)).use { it.readBytes() }

    private fun waitFor(timeoutMs: Long = 10_000, ok: () -> Boolean): Boolean {
        val end = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < end) { if (ok()) return true; Thread.sleep(100) }
        return ok()
    }

    @Before
    fun grant() {
        store.clear()
        store.lang = "en"
        shell("appops set $pkg GET_USAGE_STATS allow")
        shell("pm grant $pkg android.permission.POST_NOTIFICATIONS")
    }

    @After
    fun revoke() {
        shell("cmd notification disallow_listener $listener")
        store.clear()
    }

    @Test
    fun withAutoProtectTheWatchStartsThroughTheListener() {
        store.autoProtect = true
        shell("cmd notification allow_listener $listener")
        assertTrue("Android connected the listener", waitFor { CallWatchListener.connected != null })
        assertEquals("listener", Watch.trigger(context, "call"))
        assertTrue(Watch.active(store))
        val nm = context.getSystemService(NotificationManager::class.java)
        assertTrue("the 'looking out' note is visible", waitFor { nm.activeNotifications.any { it.id == Notify.WATCHING_ID } })
    }

    @Test
    fun whatsAppCallsFromUnsavedNumbersOpenAWindowAndNothingElseDoes() {
        store.autoProtect = true
        assertFalse(CallWatchListener.onAppCall(context, "com.whatsapp", "call", "Raju"))
        assertFalse(CallWatchListener.onAppCall(context, "com.whatsapp", "msg", "+91 70000 00998"))
        assertFalse(Watch.active(store))
        assertTrue(CallWatchListener.onAppCall(context, "com.whatsapp", "call", "+91 70000 00998"))
        assertTrue(Watch.active(store))
        assertEquals("call", Watch.lastTrigger(store))
    }

    @Test
    fun turnedOffOrRefusedFallsBackWithoutErrors() {
        store.autoProtect = false                                     // off by default
        assertFalse(CallWatchListener.onAppCall(context, "com.whatsapp", "call", "+91 70000 00998"))
        val off = Watch.trigger(context, "call")                     // never throws
        assertTrue("setting off: $off", off in setOf("service", "tap"))
        store.autoProtect = true                                      // on, but notification access refused
        shell("cmd notification disallow_listener $listener")
        assertTrue("access still granted", waitFor { !AutoProtect.accessGranted(context) })
        val refused = Watch.trigger(context, "call")
        assertTrue("access refused: $refused", refused in setOf("service", "tap"))
    }
}
