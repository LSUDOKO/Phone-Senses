package app.phonesenses

import android.Manifest
import android.app.role.RoleManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.Dp
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

/** What the app was opened with: shared text or a shared screenshot, or a screen from a notification. */
data class Incoming(val text: String? = null, val image: Uri? = null, val open: String? = null)

private val Big = Typography(
    headlineMedium = TextStyle(fontSize = 32.sp, lineHeight = 40.sp, fontWeight = FontWeight.Bold),
    titleLarge = TextStyle(fontSize = 26.sp, lineHeight = 34.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 22.sp, lineHeight = 31.sp),
    labelLarge = TextStyle(fontSize = 22.sp, fontWeight = FontWeight.SemiBold),
)

// Colours are never the only signal: every card also has a symbol and words.
private data class Tone(val bg: Color, val fg: Color, val symbol: String)
private val TONES = mapOf(
    "red" to Tone(Color(0xFFFFEBEE), Color(0xFFB71C1C), "✕"),
    "danger" to Tone(Color(0xFFFFEBEE), Color(0xFFB71C1C), "✕"),
    "caution" to Tone(Color(0xFFFFF3E0), Color(0xFFB34700), "!"),
    "amber" to Tone(Color(0xFFFFF8E1), Color(0xFF8D5A00), "…"),
    "unsure" to Tone(Color(0xFFFFF8E1), Color(0xFF8D5A00), "?"),
    "green" to Tone(Color(0xFFE8F5E9), Color(0xFF1B5E20), "✓"),
    "safe" to Tone(Color(0xFFE8F5E9), Color(0xFF1B5E20), "✓"),
)

/** Brand tokens from brand/banner.svg. Electric blue is for actions only, never for a verdict, so it can't be
 *  mistaken for "safe" or "danger". White on Electric is 7.4:1, Ink on Paper about 17:1 (WCAG AAA). */
object Brand {
    val Electric = Color(0xFF1F2BFF)
    val Ink = Color(0xFF050507)
    val Paper = Color(0xFFF1F1EE)
    val Chrome = Brush.verticalGradient(0f to Color(0xFFFFFFFF), 0.48f to Color(0xFFE4E4E8),
        0.52f to Color(0xFFA9A9B2), 1f to Color(0xFFD6D6DC))
    // Archivo ExtraBold at 112% width, subset to "Phone Senses" (SIL Open Font License). The wordmark only:
    // Archivo has no Devanagari, so every sentence uses the phone's own fonts.
    val Wordmark = FontFamily(Font(R.font.archivo_wordmark))
    private val BLOCKS = listOf(Rect(12f, 4f, 22f, 60f), Rect(12f, 4f, 34f, 14f), Rect(12f, 50f, 50f, 60f),
        Rect(40f, 24f, 50f, 60f), Rect(42f, 4f, 52f, 14f), Rect(56f, 0f, 62f, 6f))

    /** The mark (brand/mark.svg): a phone frame built from blocks; its corner breaks off as a sensing pixel. */
    @Composable
    fun Mark(size: Dp, brush: Brush = Chrome) = Canvas(Modifier.size(size)) {
        val k = this.size.minDimension / 64f
        BLOCKS.forEach { r -> drawRect(brush, Offset(r.left * k, r.top * k), Size(r.width * k, r.height * k)) }
    }

    /** The banner in miniature: chrome mark and wordmark on near-black with the electric-blue glow. */
    @Composable
    fun Header() = Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(24.dp)).background(Electric)
        .background(Brush.radialGradient(0f to Ink, 0.55f to Ink.copy(alpha = 0.9f), 1f to Color.Transparent, radius = 620f))
        .padding(horizontal = 20.dp, vertical = 28.dp).semantics(mergeDescendants = true) {},
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Mark(44.dp)
        Text("Phone Senses", style = TextStyle(brush = Chrome, fontFamily = Wordmark, fontSize = 34.sp, letterSpacing = (-1).sp))
    }
}

@Composable
fun PhoneSensesTheme(content: @Composable () -> Unit) = MaterialTheme(
    colorScheme = lightColorScheme(primary = Brand.Electric, onPrimary = Color.White, secondary = Brand.Ink,
        background = Brand.Paper, onBackground = Brand.Ink, surface = Brand.Paper, onSurface = Brand.Ink),
    typography = Big, content = content)

@Composable
private fun Page(title: String, onBack: (() -> Unit)?, lang: String, content: @Composable ColumnScope.() -> Unit) {
    if (onBack != null) BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().background(Brand.Paper).safeDrawingPadding().imePadding()
        .verticalScroll(rememberScrollState()).padding(20.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        if (onBack != null) TextButton(onClick = onBack) { Text("← " + Strings.t(lang, "back")) }
        if (title.isNotEmpty()) Text(title, style = MaterialTheme.typography.headlineMedium, color = Brand.Ink)
        content()
    }
}

@Composable
private fun BigButton(text: String, onClick: () -> Unit, primary: Boolean = true, colour: Color? = null, enabled: Boolean = true) {
    val mod = Modifier.fillMaxWidth().heightIn(min = 72.dp)
    if (primary) Button(onClick, mod, enabled = enabled,
        colors = if (colour != null) ButtonDefaults.buttonColors(containerColor = colour) else ButtonDefaults.buttonColors()) {
        Text(text, style = MaterialTheme.typography.labelLarge)
    } else OutlinedButton(onClick, mod, enabled = enabled) { Text(text, style = MaterialTheme.typography.labelLarge) }
}

@Composable
private fun Body(text: String, modifier: Modifier = Modifier) = Text(text, modifier, style = MaterialTheme.typography.bodyLarge)

@Composable
private fun Field(value: String, onChange: (String) -> Unit, label: String, phone: Boolean = false, lines: Int = 1, tag: String = label) =
    OutlinedTextField(value, onChange, Modifier.fillMaxWidth().testTag(tag), label = { Text(label, fontSize = 18.sp) },
        textStyle = MaterialTheme.typography.bodyLarge, minLines = lines, singleLine = lines == 1,
        keyboardOptions = if (phone) KeyboardOptions(keyboardType = KeyboardType.Phone) else KeyboardOptions.Default)

/** A result in colour, symbol and words: headline, reasons, one action. */
@Composable
fun ResultCard(colour: String, headline: String, lines: List<String>, action: String?) {
    val tone = TONES[colour] ?: TONES.getValue("amber")
    Column(Modifier.fillMaxWidth().background(tone.bg, RoundedCornerShape(16.dp))
        .border(3.dp, tone.fg, RoundedCornerShape(16.dp)).padding(20.dp).testTag("card-$colour"),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(tone.symbol, color = tone.fg, fontSize = 40.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.padding(8.dp))
            Text(headline, color = tone.fg, style = MaterialTheme.typography.titleLarge)
        }
        lines.forEach { Body("• $it") }
        if (action != null) Text(action, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Bold)
    }
}

private fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else List(length()) { getString(it) }

private fun dial(context: Context, number: String) =
    context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))

@Composable
fun App(store: Store, api: Api, speaker: Speaker, incoming: Incoming?, onFinish: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var lang by rememberSaveable { mutableStateOf(store.lang.ifEmpty { "en" }) }
    fun first() = when {
        store.lang.isEmpty() -> "lang"
        store.deviceId == null -> "signin"
        !store.consented -> "consent"
        else -> "home"
    }
    var screen by rememberSaveable { mutableStateOf(first()) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val t = { key: String -> Strings.t(lang, key) }
    val home = { error = null; screen = "home" }

    LaunchedEffect(incoming) {
        if (incoming != null && store.consented) {
            screen = when {
                incoming.open == "pause" -> "pause"
                incoming.text != null || incoming.image != null -> "check"
                else -> screen
            }
        }
    }

    /** Runs a backend call with one error line for the person, never a stack trace. */
    fun go(block: suspend () -> Unit) { scope.launch {
        busy = true
        error = null
        try {
            block()
        } catch (e: ApiError) {
            if (e.status == 401 && store.deviceId != null && screen !in setOf("code", "signin")) {
                store.clear(); store.lang = lang; screen = "signin"
            }
            error = when {
                e.status == 429 -> t("error_wait")
                e.status == 401 && screen == "signin" -> t("error_invite")
                e.status == 401 && screen == "code" -> t("error_code")
                else -> e.body?.optString("message")?.takeIf { it.isNotEmpty() } ?: t("error_network")
            }
        } catch (e: IOException) {
            error = t("error_network")
        } catch (e: Exception) {          // never crash in front of the person: say so calmly
            if (e is kotlinx.coroutines.CancellationException) throw e
            android.util.Log.w("PhoneSenses", "unexpected: ${e.javaClass.simpleName}")
            error = t("error_other")
        } finally {
            busy = false
        }
    } }

    PhoneSensesTheme {
        when (screen) {
            "lang" -> Page("", null, lang) {
                Brand.Header()
                Body("Choose your language / अपनी भाषा चुनें")
                BigButton("English", { lang = "en"; store.lang = "en"; screen = first() })
                BigButton("हिंदी", { lang = "hi"; store.lang = "hi"; screen = first() })
            }

            "signin" -> {
                var methods by remember { mutableStateOf<Set<String>?>(null) }
                var code by rememberSaveable { mutableStateOf("") }
                fun signedIn(out: JSONObject) {
                    store.deviceId = out.getString("device_id")
                    store.saveDeviceSecret(out.getString("device_secret"))
                    store.prefs.edit().putBoolean("name_needed", out.optBoolean("name_needed")).apply()
                    screen = "consent"
                }
                LaunchedEffect(Unit) {
                    go {
                        val list = api.call("GET", "/v1/auth/methods", signed = false).getJSONArray("methods")
                        methods = List(list.length()) { list.getString(it) }.toSet()
                    }
                }
                Page(t("signin_title"), null, lang) {
                    val m = methods
                    if (m == null) {
                        if (error != null) BigButton(t("try_again"), { screen = "lang"; screen = "signin" }, primary = false)
                    } else {
                        if ("invite" in m) {
                            Body(t("invite_hint"))
                            Field(code, { code = it.uppercase().take(20) }, t("invite_label"), tag = "invite")
                            BigButton(t("continue"), {
                                go { signedIn(api.call("POST", "/v1/auth/invite", JSONObject().put("code", code), signed = false)) }
                            }, enabled = !busy && code.count { it.isLetterOrDigit() } >= 12)
                        }
                        if ("google" in m && GoogleSignIn.available) {
                            BigButton(t("google_signin"), {
                                go {
                                    val token = GoogleSignIn.idToken(context)
                                    signedIn(api.call("POST", "/v1/auth/google", JSONObject().put("id_token", token), signed = false))
                                }
                            }, primary = "invite" !in m, enabled = !busy)
                        }
                        if ("sms" in m) TextButton({ error = null; screen = "phone" }) { Text(t("phone_instead"), fontSize = 18.sp) }
                    }
                    error?.let { Body(it) }
                }
            }

            "phone" -> {
                var phone by rememberSaveable { mutableStateOf("") }
                Page(t("phone_title"), null, lang) {
                    Field(phone, { phone = it.take(16) }, t("phone_hint"), phone = true, tag = "phone")
                    BigButton(t("send_code"), {
                        go {
                            val out = api.call("POST", "/v1/auth/start", JSONObject().put("phone", phone), signed = false)
                            store.prefs.edit().putString("phone", phone).putString("dev_code", out.optString("dev_code")).apply()
                            screen = "code"
                        }
                    }, enabled = !busy && phone.count { it.isDigit() } >= 10)
                    error?.let { Body(it) }
                }
            }

            "code" -> {
                val devCode = store.prefs.getString("dev_code", "").orEmpty()
                var code by rememberSaveable { mutableStateOf(if (BuildConfig.DEBUG) devCode else "") }
                DisposableEffect(Unit) { val stop = SmsCode.listen(context) { code = it }; onDispose { stop() } }
                Page(t("code_title"), { screen = "phone" }, lang) {
                    Body(t("code_auto"))
                    if (BuildConfig.DEBUG && devCode.isNotEmpty()) Body(Strings.t(lang, "dev_code", "code" to devCode))
                    Field(code, { code = it.filter(Char::isDigit).take(6) }, "123456", phone = true, tag = "code")
                    BigButton(t("continue"), {
                        go {
                            val out = api.call("POST", "/v1/auth/verify", JSONObject()
                                .put("phone", store.prefs.getString("phone", "")).put("code", code), signed = false)
                            store.deviceId = out.getString("device_id")
                            store.saveDeviceSecret(out.getString("device_secret"))
                            store.prefs.edit().remove("dev_code").putBoolean("name_needed", out.optBoolean("name_needed")).apply()
                            screen = "consent"
                        }
                    }, enabled = !busy && code.length == 6)
                    error?.let { Body(it) }
                }
            }

            "consent" -> {
                var disclosure by remember { mutableStateOf("") }
                var name by rememberSaveable { mutableStateOf("") }
                LaunchedEffect(lang) { go { disclosure = api.get("/v1/consent?lang=$lang").getString("disclosure") } }
                Page(t("consent_title"), null, lang) {
                    Body(disclosure, Modifier.testTag("disclosure"))
                    val nameNeeded = store.prefs.getBoolean("name_needed", false)
                    Field(name, { name = it.take(40) }, t(if (nameNeeded) "name_required_label" else "name_label"), tag = "name")
                    BigButton(t("agree"), {
                        go {
                            api.post("/v1/consent", JSONObject().put("agree", true).put("lang", lang).put("name", name))
                            store.consented = true
                            screen = if (incoming?.text != null || incoming?.image != null) "check" else "home"
                        }
                    }, enabled = !busy && disclosure.isNotEmpty() && (!nameNeeded || name.isNotBlank()))
                    error?.let { Body(it) }
                }
            }

            "home" -> Page("", null, lang) {
                Brand.Header()
                BigButton(t("home_check"), { screen = "check" })
                BigButton(t("home_verify"), { screen = "verify" })
                BigButton(t("home_family"), { screen = "family" }, primary = false)
                BigButton(t("home_recover"), { screen = "recover" }, colour = Color(0xFFB71C1C))
                TextButton({ screen = "settings" }) { Text(t("home_settings"), fontSize = 20.sp) }
            }

            "check" -> CheckScreen(lang, store, api, speaker, incoming, ::go, busy, error, home)

            "verify" -> VerifyScreen(lang, store, api, speaker, ::go, busy, error, home) { screen = "family" }

            "family" -> FamilyScreen(lang, store, api, ::go, busy, error, home)

            "pause" -> {
                LaunchedEffect(Unit) { if (store.simpleMode) speaker.say(t("pause_title") + " " + t("pause_rush"), lang) }
                Page(t("pause_title"), null, lang) {
                    BackHandler(onBack = home)
                    Body(t(if (Watch.lastTrigger(store) == "check") "pause_why_check" else "pause_why_call"))
                    Body(t("pause_rush"))
                    val family = store.familyName
                    val number = store.familyPhone
                    if (family != null && number != null) {
                        BigButton(Strings.t(lang, "pause_call", "name" to family), { dial(context, number) })
                        BigButton(t("pause_home"), home, primary = false)
                    } else {
                        BigButton(t("pause_home"), home)
                    }
                    TextButton(onFinish) { Text(t("pause_ok"), fontSize = 18.sp) }
                }
            }

            "recover" -> {
                var steps by remember { mutableStateOf(listOf(t("recover_offline"))) }
                var title by remember { mutableStateOf(t("home_recover")) }
                LaunchedEffect(lang) {
                    runCatching { api.get("/v1/recover?lang=$lang") }.onSuccess {
                        title = it.getString("title"); steps = it.getJSONArray("steps").strings()
                    }
                }
                Page(title, home, lang) {
                    BigButton(t("recover_call"), { dial(context, "1930") }, colour = Color(0xFFB71C1C))
                    steps.forEachIndexed { i, s -> Body("${i + 1}. $s") }
                }
            }

            "settings" -> SettingsScreen(lang, store, api, ::go, home, onLang = { lang = it; store.lang = it }) {
                store.clear(); lang = "en"; screen = "lang"
            }
        }
    }
}

@Composable
private fun CheckScreen(lang: String, store: Store, api: Api, speaker: Speaker, incoming: Incoming?,
                        go: (suspend () -> Unit) -> Unit, busy: Boolean, error: String?, onBack: () -> Unit) {
    val context = LocalContext.current
    var text by rememberSaveable { mutableStateOf(incoming?.text.orEmpty()) }
    var result by remember { mutableStateOf<JSONObject?>(null) }
    val t = { key: String -> Strings.t(lang, key) }

    fun show(res: JSONObject) {
        result = res
        if (res.getString("verdict") in setOf("danger", "caution")) Watch.trigger(context, "check")
        if (store.simpleMode) speaker.say(res.getString("headline") + " " + res.getString("action"), lang)
    }
    fun checkText(body: String) = go { show(api.post("/v1/check", JSONObject().put("text", body))) }
    fun checkImage(uri: Uri) = go {
        text = ""                                 // the result is about the picture, not an older message
        // On the phone; only the text goes to the server. A picture we may not open or cannot read is "unreadable".
        val read = runCatching { Ocr.read(context, uri) }.getOrDefault("")
        if (read.isBlank()) show(JSONObject().put("verdict", "unsure").put("headline", t("unreadable"))
            .put("reasons", JSONArray()).put("action", "")) else show(api.post("/v1/check", JSONObject().put("text", read)))
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> uri?.let(::checkImage) }
    LaunchedEffect(incoming) {
        incoming?.image?.let(::checkImage)
        if (incoming?.text != null) checkText(incoming.text)
    }

    Page(t("home_check"), onBack, lang) {
        result?.let { r ->                       // the answer first: nobody should have to scroll to it
            ResultCard(r.getString("verdict"), r.getString("headline"), r.optJSONArray("reasons").strings(),
                r.optString("action").ifEmpty { null })
            BigButton(t("read_aloud"), { speaker.say(r.getString("headline") + " " + r.optString("action"), lang) }, primary = false)
            key(r) { FeedbackBox(lang, api, r) }
        }
        Field(text, { text = it.take(10_000) }, t("check_paste"), lines = 4, tag = "message")
        BigButton(if (busy) t("checking") else t("check_button"), { checkText(text) }, enabled = !busy && text.isNotBlank())
        BigButton(t("check_photo"), {
            pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
        }, primary = false, enabled = !busy)
        error?.let { Body(it) }
    }
}

@Composable
private fun VerifyScreen(lang: String, store: Store, api: Api, speaker: Speaker, go: (suspend () -> Unit) -> Unit,
                         busy: Boolean, error: String?, onBack: () -> Unit, toFamily: () -> Unit) {
    var members by remember { mutableStateOf<List<JSONObject>?>(null) }
    var card by remember { mutableStateOf<JSONObject?>(null) }
    val t = { key: String -> Strings.t(lang, key) }
    LaunchedEffect(Unit) {
        go {
            val all = api.get("/v1/family").getJSONArray("members")
            members = List(all.length()) { all.getJSONObject(it) }.filter { it.getString("status") == "active" }
            members?.firstOrNull()?.let { store.familyName = it.getString("name"); store.familyPhone = it.getString("phone") }
        }
    }
    val id = card?.optInt("id")
    LaunchedEffect(id) {                        // poll while the answer is not in; stop when it is red or green
        var spoken = ""
        while (id != null) {
            delay(3_000)
            runCatching { api.get("/v1/verify/$id") }.onSuccess {
                card = it
                if (store.simpleMode && it.getString("colour") != "amber" && spoken != it.getString("headline")) {
                    spoken = it.getString("headline"); speaker.say(spoken, lang)
                }
            }
            if (card?.optString("colour") in setOf("red", "green")) break
        }
    }

    Page(t("verify_title"), onBack, lang) {
        val c = card
        if (c != null) {
            ResultCard(c.getString("colour"), c.getString("headline"),
                listOfNotNull(c.optString("hint").takeIf { it.isNotEmpty() && it != "null" }), null)
            if (c.getString("colour") == "amber") Body(t("verify_wait"))
        } else if (members?.isEmpty() == true) {
            Body(t("verify_none"))
            BigButton(t("home_family"), toFamily)
        } else {
            members?.forEach { m ->
                BigButton(m.getString("name"), {
                    go { card = api.post("/v1/verify", JSONObject().put("member_id", m.getInt("id"))) }
                }, enabled = !busy)
            }
        }
        error?.let { Body(it) }
    }
}

@Composable
private fun FamilyScreen(lang: String, store: Store, api: Api, go: (suspend () -> Unit) -> Unit, busy: Boolean,
                         error: String?, onBack: () -> Unit) {
    val context = LocalContext.current
    var members by remember { mutableStateOf(listOf<JSONObject>()) }
    var name by rememberSaveable { mutableStateOf("") }
    var phone by rememberSaveable { mutableStateOf("") }
    var invite by remember { mutableStateOf<JSONObject?>(null) }
    val t = { key: String -> Strings.t(lang, key) }
    fun load() = go {
        val all = api.get("/v1/family").getJSONArray("members")
        members = List(all.length()) { all.getJSONObject(it) }
        members.firstOrNull { it.getString("status") == "active" }?.let {
            store.familyName = it.getString("name"); store.familyPhone = it.getString("phone")
        }
    }
    LaunchedEffect(Unit) { load() }

    Page(t("home_family"), onBack, lang) {
        members.forEach { m ->
            Column(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(12.dp)).padding(16.dp)) {
                Text(m.getString("name"), style = MaterialTheme.typography.titleLarge)
                Body(t("status_" + m.getString("status")))
            }
        }
        val inv = invite
        if (inv != null) {
            Body(inv.getString("share_text"), Modifier.testTag("share_text"))
            BigButton(t("family_send"), {
                val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, inv.getString("share_text"))
                val whatsapp = runCatching { context.packageManager.getPackageInfo("com.whatsapp", 0) }.isSuccess
                context.startActivity(if (whatsapp) send.setPackage("com.whatsapp") else Intent.createChooser(send, null))
            })
            AutoProtectOffer(lang)
        } else {
            Spacer(Modifier.height(8.dp))
            Field(name, { name = it.take(40) }, t("family_name"), tag = "family_name")
            Field(phone, { phone = it.take(16) }, t("family_phone"), phone = true, tag = "family_phone")
            BigButton(t("family_add"), {
                go {
                    invite = api.post("/v1/family", JSONObject().put("name", name).put("phone", phone))
                    load()
                }
            }, enabled = !busy && name.isNotBlank() && phone.count { it.isDigit() } >= 10)
        }
        error?.let { Body(it) }
    }
}

@Composable
private fun SettingsScreen(lang: String, store: Store, api: Api, go: (suspend () -> Unit) -> Unit, onBack: () -> Unit,
                           onLang: (String) -> Unit, onDeleted: () -> Unit) {
    val context = LocalContext.current
    val t = { key: String -> Strings.t(lang, key) }
    var refresh by remember { mutableStateOf(0) }
    val roles = context.getSystemService(RoleManager::class.java)
    val roleLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { refresh++ }
    val notifyLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { refresh++ }
    var simple by remember { mutableStateOf(store.simpleMode) }
    var minutes by remember { mutableStateOf(store.watchMinutes) }
    var confirm by remember { mutableStateOf(false) }

    @Composable
    fun Toggle(label: String, on: Boolean, enable: () -> Unit) = Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Body(label, Modifier.weight(1f))
        if (on) Text("✓ " + t("is_on"), color = Brand.Electric, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        else Button(enable) { Text(t("turn_on"), fontSize = 18.sp) }
    }

    Page(t("home_settings"), onBack, lang) {
        key(refresh) {
            Text(t("settings_lang"), style = MaterialTheme.typography.titleLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedButton({ onLang("en") }) { Text((if (lang == "en") "✓ " else "") + "English", fontSize = 20.sp) }
                OutlinedButton({ onLang("hi") }) { Text((if (lang == "hi") "✓ " else "") + "हिंदी", fontSize = 20.sp) }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Body(t("simple_mode"), Modifier.weight(1f))
                Switch(simple, { simple = it; store.simpleMode = it })
            }
            Text(t("protect_title"), style = MaterialTheme.typography.titleLarge)
            Toggle(t("protect_notify"), Watch.canNotify(context)) {
                if (Build.VERSION.SDK_INT >= 33) notifyLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
            Toggle(t("protect_calls"), roles.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)) {
                roleLauncher.launch(roles.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING))
            }
            Toggle(t("protect_usage"), Watch.hasUsageAccess(context)) {
                roleLauncher.launch(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Body(t("auto_title"), Modifier.weight(1f))
                Switch(store.autoProtect && AutoProtect.accessGranted(context), { on ->
                    store.autoProtect = on
                    if (on && !AutoProtect.accessGranted(context)) roleLauncher.launch(AutoProtect.settingsIntent(context))
                    refresh++
                }, Modifier.testTag("auto_protect"))
            }
            Body(t("watch_minutes"))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Watch.CHOICES.forEach { n ->
                    OutlinedButton({ minutes = n; store.watchMinutes = n }, Modifier.weight(1f),
                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 4.dp, vertical = 10.dp)) {
                        Text((if (minutes == n) "✓ " else "") + Strings.t(lang, "minutes", "n" to n), fontSize = 18.sp, maxLines = 1)
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
            if (!confirm) BigButton(t("delete_data"), { confirm = true }, primary = false)
            else {
                Body(t("delete_confirm"))
                BigButton(t("yes_delete"), { go { api.call("DELETE", "/v1/me"); onDeleted() } }, colour = Color(0xFFB71C1C))
            }
        }
    }
}

/** Offered while the organiser sets up a parent's phone: off by default, and nothing breaks if refused. */
@Composable
fun AutoProtectOffer(lang: String) {
    val context = LocalContext.current
    val store = remember { Store(context) }
    var on by remember { mutableStateOf(AutoProtect.on(context)) }
    val settings = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        on = AutoProtect.on(context)
    }
    if (on) return
    Column(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(16.dp))
        .border(2.dp, Brand.Electric, RoundedCornerShape(16.dp)).padding(18.dp).testTag("auto_offer"),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(Strings.t(lang, "auto_title"), style = MaterialTheme.typography.titleLarge)
        Body(Strings.t(lang, "auto_text", "n" to store.watchMinutes))
        BigButton(Strings.t(lang, "turn_on"), {
            store.autoProtect = true
            if (AutoProtect.accessGranted(context)) on = true else settings.launch(AutoProtect.settingsIntent(context))
        })
    }
}

/** "Was this right?" under a verdict. Sends the verdict, its reason codes and an optional note: never the
 *  message. Kept by the server only for its short retention; the yes/no also counts toward pilot metrics. */
@Composable
fun FeedbackBox(lang: String, api: Api, result: JSONObject) {
    val scope = rememberCoroutineScope()
    var right by remember { mutableStateOf<Boolean?>(null) }
    var note by remember { mutableStateOf("") }
    var sent by remember { mutableStateOf(false) }
    val t = { key: String -> Strings.t(lang, key) }
    fun send(withNote: Boolean) {
        val body = JSONObject().put("verdict", result.getString("verdict")).put("right", right == true)
            .put("reason_codes", result.optJSONArray("reason_codes") ?: JSONArray())
        if (withNote && note.isNotBlank()) body.put("note", note.trim().take(500))
        sent = true                                   // thank the person at once; a lost feedback is not their problem
        scope.launch { runCatching { api.post("/v1/feedback", body) } }
    }
    Column(Modifier.fillMaxWidth().background(Color.White, RoundedCornerShape(16.dp)).padding(16.dp).testTag("feedback"),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        when {
            sent -> Body(t("fb_thanks"))
            right == null -> {
                Text(t("fb_question"), style = MaterialTheme.typography.titleLarge)
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedButton({ right = true }, Modifier.weight(1f).heightIn(min = 60.dp)) { Text(t("fb_yes"), fontSize = 18.sp) }
                    OutlinedButton({ right = false }, Modifier.weight(1f).heightIn(min = 60.dp)) { Text(t("fb_no"), fontSize = 18.sp) }
                }
            }
            else -> {
                Field(note, { note = it.take(500) }, t("fb_note"), lines = 2, tag = "fb_note")
                BigButton(t("fb_send"), { send(withNote = true) })
                TextButton({ send(withNote = false) }) { Text(t("fb_skip"), fontSize = 18.sp) }
            }
        }
    }
}
