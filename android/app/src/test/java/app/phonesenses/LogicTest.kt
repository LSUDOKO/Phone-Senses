package app.phonesenses

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LogicTest {
    @Test
    fun signatureMatchesTheBackend() {
        // Computed by backend.auth.sign (Python) with the same inputs.
        assertEquals("42a52e0c67d61e265737f61a36f7bff412043b4a255f14dba554d724b8d6289c",
            Signer.sign("s3cret", "POST", "/v1/check?lang=hi", "1796000000", "abc123", "{\"text\":\"hi\"}".toByteArray()))
        assertEquals("25b46ba88b6bcdd6ab8020cca9f799b0fbd99e796d69721461ad18f1f1e60957",
            Signer.sign("s3cret", "get", "/v1/family", "1796000000", "n", ByteArray(0)))
        assertEquals(32, Signer.nonce().length)
    }

    @Test
    fun everyStringExistsInBothLanguagesWithTheSamePlaceholders() {
        assertEquals(Strings.en.keys, Strings.hi.keys)
        val slot = Regex("\\{\\w+\\}")
        for ((k, v) in Strings.en) {
            assertEquals(k, slot.findAll(v).map { it.value }.toSet(), slot.findAll(Strings.hi.getValue(k)).map { it.value }.toSet())
        }
        assertEquals("Call Raju", Strings.t("en", "pause_call", "name" to "Raju"))
        assertEquals("Raju को कॉल करें", Strings.t("hi", "pause_call", "name" to "Raju"))
        assertEquals(Strings.en["back"], Strings.t("ta", "back"))
    }

    @Test
    fun noWarningCallsAnyoneAScammer() {
        for (lang in listOf(Strings.en, Strings.hi)) for (key in listOf("call_title", "call_text", "pause_why_call", "upi_text")) {
            assertFalse(key, lang.getValue(key).lowercase().contains("scam") || lang.getValue(key).contains("धोखा"))
        }
    }

    @Test
    fun paymentAppsAndInternationalCalls() {
        assertTrue(Watch.isPaymentApp("com.phonepe.app") && Watch.isPaymentApp("net.one97.paytm"))
        assertFalse(Watch.isPaymentApp("com.whatsapp") || Watch.isPaymentApp(null))
        assertTrue(CallGuard.isInternational("+44 7700 900123") && CallGuard.isInternational("0044 7700900123"))
        assertFalse(CallGuard.isInternational("+91 70000 00999") || CallGuard.isInternational("07000000999") ||
            CallGuard.isInternational(""))
        assertEquals(listOf(15, 30, 60), Watch.CHOICES)
        assertEquals(30, Watch.DEFAULT_MINUTES)
    }

    @Test
    fun appCallsFromUnsavedNumbersOnly() {
        assertTrue(VoipCalls.isUnknownCall("com.whatsapp", "call", "+91 70000 00998"))
        assertTrue(VoipCalls.isUnknownCall("org.telegram.messenger", "missed_call", "+44 7700 900123"))
        assertFalse(VoipCalls.isUnknownCall("com.whatsapp", "call", "Raju"))                // a saved contact
        assertFalse(VoipCalls.isUnknownCall("com.whatsapp", "msg", "+91 70000 00998"))     // a message, not a call
        assertFalse(VoipCalls.isUnknownCall("com.example.sms", "call", "+91 70000 00998"))  // not a calling app
        assertFalse(VoipCalls.isCall("com.whatsapp", null))
    }

    @Test
    fun unverifiedPaymentAppsAreKeptApart() {
        assertTrue(Watch.PAYMENT_APPS.intersect(Watch.UNVERIFIED_PAYMENT_APPS).isEmpty())
        assertTrue(Watch.isPaymentApp("com.sbi.lotusintouch"))
    }
}
