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
        Notify.warn(this, 3, Strings.t(lang, "call_title"), text, "pause",
            watchAction = Strings.t(lang, "watch_action").takeIf { Watch.hasUsageAccess(this) })
        Watch.trigger(this, "call")
    }

    companion object {
        fun isInternational(number: String): Boolean {
            val n = number.filter { it.isDigit() || it == '+' }
            return (n.startsWith("+") && !n.startsWith("+91")) || (n.startsWith("00") && !n.startsWith("0091"))
        }
    }
}
