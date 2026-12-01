package app.phonesenses

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.speech.tts.TextToSpeech
import androidx.core.content.ContextCompat
import com.google.android.gms.auth.api.phone.SmsRetriever
import com.google.android.gms.common.api.CommonStatusCodes
import com.google.android.gms.common.api.Status
import com.google.android.gms.tasks.Task
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.devanagari.DevanagariTextRecognizerOptions
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.Locale
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

suspend fun <T> Task<T>.await(): T = suspendCancellableCoroutine { c ->
    addOnSuccessListener { c.resume(it) }
    addOnFailureListener { c.resumeWithException(it) }
}

/** Screenshot text, read on the phone with ML Kit: the image never leaves the device. */
object Ocr {
    private val DEVANAGARI = Regex("[\\u0900-\\u097F]")

    suspend fun read(context: Context, uri: Uri): String {
        val image = InputImage.fromFilePath(context, uri)
        val hindi = TextRecognition.getClient(DevanagariTextRecognizerOptions.Builder().build()).process(image).await().text
        if (DEVANAGARI.containsMatchIn(hindi)) return hindi
        return TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS).process(image).await().text
    }
}

/** Reads our sign-in SMS with the SMS Retriever API: no READ_SMS permission. The SMS must end with this
 *  app's hash (backend ANDROID_APP_HASH). */
object SmsCode {
    private val CODE = Regex("\\b(\\d{6})\\b")

    fun listen(context: Context, onCode: (String) -> Unit): () -> Unit {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                val extras = intent.extras ?: return
                @Suppress("DEPRECATION")
                val status = extras.get(SmsRetriever.EXTRA_STATUS) as? Status ?: return
                if (status.statusCode != CommonStatusCodes.SUCCESS) return
                CODE.find(extras.getString(SmsRetriever.EXTRA_SMS_MESSAGE).orEmpty())?.let { onCode(it.groupValues[1]) }
            }
        }
        runCatching {
            SmsRetriever.getClient(context).startSmsRetriever()
                .addOnSuccessListener { android.util.Log.i("PhoneSenses", "sms retriever started") }
                .addOnFailureListener { android.util.Log.w("PhoneSenses", "sms retriever failed: ${it.javaClass.simpleName}") }
        }
        if (BuildConfig.DEBUG) android.util.Log.i("PhoneSenses", "app hash ${appHash(context)}")
        ContextCompat.registerReceiver(context, receiver, IntentFilter(SmsRetriever.SMS_RETRIEVED_ACTION),
            SmsRetriever.SEND_PERMISSION, null, ContextCompat.RECEIVER_EXPORTED)
        return { runCatching { context.unregisterReceiver(receiver) } }
    }

    /** The 11-character hash the sign-in SMS must end with (set it as the backend's ANDROID_APP_HASH). */
    fun appHash(context: Context): String {
        val info = context.packageManager.getPackageInfo(context.packageName, android.content.pm.PackageManager.GET_SIGNING_CERTIFICATES)
        val cert = info.signingInfo!!.apkContentsSigners[0].toCharsString()
        val digest = java.security.MessageDigest.getInstance("SHA-256").digest("${context.packageName} $cert".toByteArray())
        return android.util.Base64.encodeToString(digest.copyOf(9), android.util.Base64.NO_PADDING or android.util.Base64.NO_WRAP).take(11)
    }
}

/** Reads text aloud in Hindi or English. Silent (never crashes) when the phone has no voice for it. */
class Speaker(context: Context) {
    private var ready = false
    private val tts = TextToSpeech(context.applicationContext) { ready = it == TextToSpeech.SUCCESS }

    fun say(text: String, lang: String) {
        if (!ready) return
        tts.language = if (lang == "hi") Locale("hi", "IN") else Locale("en", "IN")
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "phonesenses")
    }

    fun close() = tts.shutdown()
}

/** Optional Google sign-in with Android's Credential Manager. Shown only when this build has a web client ID
 *  (-Pphonesenses.googleWebClientId) and the server lists "google". The backend checks the token's signature and
 *  keeps only Google's account id. */
object GoogleSignIn {
    val available get() = BuildConfig.GOOGLE_WEB_CLIENT_ID.isNotEmpty()

    suspend fun idToken(activity: Context): String {
        val option = com.google.android.libraries.identity.googleid.GetGoogleIdOption.Builder()
            .setServerClientId(BuildConfig.GOOGLE_WEB_CLIENT_ID).setFilterByAuthorizedAccounts(false).build()
        val request = androidx.credentials.GetCredentialRequest.Builder().addCredentialOption(option).build()
        val credential = androidx.credentials.CredentialManager.create(activity).getCredential(activity, request).credential
        require(credential is androidx.credentials.CustomCredential && credential.type ==
            com.google.android.libraries.identity.googleid.GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) { "not a Google credential" }
        return com.google.android.libraries.identity.googleid.GoogleIdTokenCredential.createFrom(credential.data).idToken
    }
}
