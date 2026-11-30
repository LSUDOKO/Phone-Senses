package app.phonesenses

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** The same request signature as the backend and the phone helper:
 *  HMAC-SHA256(secret, METHOD \n path?query \n timestamp \n nonce \n sha256(body)). */
object Signer {
    fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    fun sign(secret: String, method: String, path: String, ts: String, nonce: String, body: ByteArray): String {
        val bodyHash = hex(MessageDigest.getInstance("SHA-256").digest(body))
        val msg = listOf(method.uppercase(), path, ts, nonce, bodyHash).joinToString("\n")
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(secret.toByteArray(), "HmacSHA256")) }
        return hex(mac.doFinal(msg.toByteArray()))
    }

    fun nonce(): String = hex(ByteArray(16).also { SecureRandom().nextBytes(it) })
}

/** Small settings and the device credentials. ponytail: plain app-private prefs; wrap the device secret
 *  with an Android Keystore key before release. */
class Store(context: Context) {
    val prefs: SharedPreferences = context.getSharedPreferences("phonesenses", Context.MODE_PRIVATE)
    var lang: String
        get() = prefs.getString("lang", "") ?: ""
        set(v) = prefs.edit().putString("lang", v).apply()
    var deviceId: String?
        get() = prefs.getString("device_id", null)
        set(v) = prefs.edit().putString("device_id", v).apply()
    var deviceSecret: String?
        get() = prefs.getString("device_secret", null)
        set(v) = prefs.edit().putString("device_secret", v).apply()
    var consented: Boolean
        get() = prefs.getBoolean("consented", false)
        set(v) = prefs.edit().putBoolean("consented", v).apply()
    var simpleMode: Boolean
        get() = prefs.getBoolean("simple_mode", false)
        set(v) = prefs.edit().putBoolean("simple_mode", v).apply()
    var watchMinutes: Int
        get() = prefs.getInt("watch_minutes", Watch.DEFAULT_MINUTES)
        set(v) = prefs.edit().putInt("watch_minutes", v).apply()
    /** The first family member who accepted, for the Pause screen's "Call ..." button (works offline). */
    var familyName: String?
        get() = prefs.getString("family_name", null)
        set(v) = prefs.edit().putString("family_name", v).apply()
    var familyPhone: String?
        get() = prefs.getString("family_phone", null)
        set(v) = prefs.edit().putString("family_phone", v).apply()

    fun clear() = prefs.edit().clear().apply()
}

class ApiError(val status: Int, val body: JSONObject?) : Exception("HTTP $status")

class Api(private val store: Store, private val base: String = BuildConfig.BACKEND_URL) {
    init {
        require(base.startsWith("https://") || BuildConfig.DEBUG) { "release builds talk to the backend over https only" }
    }

    suspend fun call(method: String, path: String, json: JSONObject? = null, raw: ByteArray? = null,
                     signed: Boolean = true): JSONObject = withContext(Dispatchers.IO) {
        val body = raw ?: json?.toString()?.toByteArray() ?: ByteArray(0)
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 10_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("Content-Type", if (raw != null) "application/octet-stream" else "application/json")
            if (signed) {
                val id = store.deviceId ?: throw ApiError(401, null)
                val secret = store.deviceSecret ?: throw ApiError(401, null)
                val ts = (System.currentTimeMillis() / 1000).toString()
                val nonce = Signer.nonce()
                conn.setRequestProperty("X-PS-Device", id)
                conn.setRequestProperty("X-PS-Timestamp", ts)
                conn.setRequestProperty("X-PS-Nonce", nonce)
                conn.setRequestProperty("X-PS-Signature", Signer.sign(secret, method, path, ts, nonce, body))
            }
            if (method != "GET" && method != "DELETE" || body.isNotEmpty()) {
                conn.doOutput = true
                conn.outputStream.use { it.write(body) }
            }
            val status = conn.responseCode
            val text = (if (status < 400) conn.inputStream else conn.errorStream)?.bufferedReader()?.readText().orEmpty()
            val parsed = runCatching { JSONObject(text) }.getOrNull()
            if (status >= 400) throw ApiError(status, parsed)
            parsed ?: JSONObject()
        } finally {
            conn.disconnect()
        }
    }

    suspend fun get(path: String) = call("GET", path)
    suspend fun post(path: String, json: JSONObject) = call("POST", path, json)
}
