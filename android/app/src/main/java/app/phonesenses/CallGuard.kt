package app.phonesenses

import android.telecom.Call
import android.telecom.CallScreeningService

/** Offline warnings for calls from numbers not in contacts: Android only asks the screening app about
 *  those, so no contacts or call-log permission is needed. It always lets the call through. */
class CallGuard : CallScreeningService() {
    override fun onScreenCall(details: Call.Details) {
        respondToCall(details, CallResponse.Builder().build())      // never block, reject or silence
        if (details.callDirection != Call.Details.DIRECTION_INCOMING) return
        val number = details.handle?.schemeSpecificPart.orEmpty()
        val lang = Store(this).lang.ifEmpty { "en" }
        val text = Strings.t(lang, "call_text") + if (isInternational(number)) " " + Strings.t(lang, "call_intl") else ""
        // With Protect me automatically on, the watch starts here, in the background. Otherwise Android refuses a
        // background start and the warning carries a button that starts it.
        val how = Watch.trigger(this, "call")
        android.util.Log.i("PhoneSenses", "call warning; watch: $how")
        Notify.warn(this, 3, Strings.t(lang, "call_title"), text, "pause",
            watchAction = Strings.t(lang, "watch_action").takeIf { how == "tap" })
    }

    companion object {
        fun isInternational(number: String): Boolean {
            val n = number.filter { it.isDigit() || it == '+' }
            return (n.startsWith("+") && !n.startsWith("+91")) || (n.startsWith("00") && !n.startsWith("0091"))
        }
    }
}
