package app.phonesenses

import android.content.Intent
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.After
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.net.HttpURLConnection
import java.net.URL
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.random.Random

@OptIn(ExperimentalTestApi::class)
@RunWith(AndroidJUnit4::class)
class AppTest {
    @get:Rule
    val compose = createEmptyComposeRule()
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private var scenario: ActivityScenario<MainActivity>? = null

    @After
    fun close() {
        scenario?.close()
    }

    private fun launch(setup: (Store) -> Unit = {}, intent: Intent? = null) {
        Store(context).apply { clear(); setup(this) }
        scenario = if (intent != null) ActivityScenario.launch(intent) else ActivityScenario.launch(MainActivity::class.java)
    }

    private fun waitFor(text: String, timeoutMs: Long = 15_000) =
        compose.waitUntilAtLeastOneExists(hasText(text, substring = true), timeoutMs)

    private fun tap(text: String) = compose.onNodeWithText(text).performScrollTo().performClick()

    // --- offline: no backend needed ---------------------------------------------------------------

    @Test
    fun pauseScreenOffersOneClearAction() {
        val intent = Intent(context, MainActivity::class.java).putExtra("open", "pause")
        launch({ it.lang = "en"; it.deviceId = "d"; it.consented = true
                 it.familyName = "Raju"; it.familyPhone = "+919000000102"; Watch.start(it, "call") }, intent)
        waitFor("Wait a moment before you pay.")
        compose.onNodeWithText("A number that isn't in your contacts called you", substring = true).assertIsDisplayed()
        compose.onNodeWithText("Call Raju").assertIsDisplayed()
        compose.onNodeWithText("I'm sure. Continue").assertIsDisplayed()
    }

    @Test
    fun hindiPauseScreen() {
        val intent = Intent(context, MainActivity::class.java).putExtra("open", "pause")
        launch({ it.lang = "hi"; it.deviceId = "d"; it.consented = true; Watch.start(it, "check") }, intent)
        waitFor("भुगतान से पहले एक पल रुकिए।")
        compose.onNodeWithText("आपने जो मैसेज जाँचा", substring = true).assertIsDisplayed()
        compose.onNodeWithText("वापस जाएं").assertIsDisplayed()           // no family saved: go back is the action
    }

    // --- end to end against the dev backend (10.0.2.2:8000, ENV=dev, mock WhatsApp) ----------------

    private val secret = InstrumentationRegistry.getArguments().getString("webhookSecret").orEmpty()
    private val base = BuildConfig.BACKEND_URL

    private fun http(method: String, path: String, body: String? = null, headers: Map<String, String> = emptyMap()): String {
        val c = URL(base + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        headers.forEach(c::setRequestProperty)
        if (body != null) { c.doOutput = true; c.outputStream.use { it.write(body.toByteArray()) } }
        return (if (c.responseCode < 400) c.inputStream else c.errorStream).bufferedReader().readText().also { c.disconnect() }
    }

    /** Plays the family member on WhatsApp: a webhook call signed like Meta signs it. */
    private fun whatsapp(from: String, message: JSONObject) {
        val body = JSONObject().put("entry", org.json.JSONArray().put(JSONObject().put("changes", org.json.JSONArray()
            .put(JSONObject().put("value", JSONObject().put("messages", org.json.JSONArray().put(message
                .put("from", from.removePrefix("+")).put("id", "wamid.${Random.nextLong()}")
                .put("timestamp", (System.currentTimeMillis() / 1000).toString())))))))).toString()
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(secret.toByteArray(), "HmacSHA256")) }
        http("POST", "/webhook/whatsapp", body, mapOf("X-Hub-Signature-256" to "sha256=" + Signer.hex(mac.doFinal(body.toByteArray()))))
    }

    @Test
    fun onboardingCheckAnythingAndKinVerify() {
        assumeTrue("needs the dev backend and -Pphonesenses.webhookSecret", secret.isNotEmpty() &&
            runCatching { http("GET", "/health").contains("ok") }.getOrDefault(false))
        val son = "9" + (100_000_000 + Random.nextInt(800_000_000))
        launch()

        // Onboarding as pilot families do it: language, invite code, disclosure, name.
        val invite = JSONObject(http("POST", "/dev/invites")).getString("code")
        tap("English")
        waitFor("Invite code")
        compose.onNodeWithTag("invite").performTextInput(invite.lowercase())
        tap("Continue")
        waitFor("Screenshots are read on your phone")
        compose.onNodeWithTag("name").performTextInput("Mummy")
        tap("I agree")

        // Check anything.
        waitFor("Check a message")
        tap("Check a message")
        compose.onNodeWithTag("message").performTextInput(
            "Dear Customer, your SBI account will be BLOCKED today. Update KYC at http://sbi-kyc-update.top or call 7000000999.")
        tap("Check")
        waitFor("This looks like a scam.")
        compose.onNodeWithTag("card-danger").assertIsDisplayed()
        tap("No, wrong")                                         // "Was this right?" with a short note
        compose.onNodeWithTag("fb_note").performTextInput("It was really my bank")
        tap("Send")
        waitFor("Thank you. This helps us get better.")
        tap("← Back")

        // Family: the invite, then the son accepts on WhatsApp.
        tap("My family")
        compose.onNodeWithTag("family_name").performTextInput("Raju")
        compose.onNodeWithTag("family_phone").performTextInput(son)
        tap("Add family")
        compose.waitUntilAtLeastOneExists(androidx.compose.ui.test.hasTestTag("share_text"), 15_000)
        val share = compose.onNodeWithTag("share_text").fetchSemanticsNode().config[SemanticsProperties.Text].joinToString()
        val code = Regex("JOIN%20([A-Z]{8})").find(share)!!.groupValues[1]
        whatsapp("+91$son", JSONObject().put("type", "text").put("text", JSONObject().put("body", "JOIN $code")))
        tap("← Back")

        // Kin Verify: amber while waiting, red only after his explicit "No, it's not me".
        tap("Is it really them?")
        waitFor("Raju")
        tap("Raju")
        waitFor("Not confirmed yet. Don't send money until Raju confirms.")
        compose.onNodeWithTag("card-amber").assertIsDisplayed()
        val outbox = JSONObject(http("GET", "/dev/whatsapp/outbox")).getJSONArray("messages")
        val ask = (outbox.length() - 1 downTo 0).map { outbox.getJSONObject(it) }
            .first { it.optString("name") == "kin_verify_request" && it.getString("to") == "+91$son" }
        val no = ask.getJSONArray("buttons").getString(1)
        whatsapp("+91$son", JSONObject().put("type", "button").put("button", JSONObject().put("payload", no).put("text", "No, it's not me")))
        waitFor("Raju says this is NOT them. Do not pay.")
        compose.onNodeWithTag("card-red").assertIsDisplayed()
    }
}
