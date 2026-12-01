package app.phonesenses

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import android.security.keystore.KeyProtection
import java.security.Key
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.SecretKeySpec

/** The same request signature as the backend and the phone helper:
 *  HMAC-SHA256(secret, METHOD \n path?query \n timestamp \n nonce \n sha256(body)). */
object Signer {
    fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    fun sign(secret: String, method: String, path: String, ts: String, nonce: String, body: ByteArray) =
        sign(SecretKeySpec(secret.toByteArray(), "HmacSHA256"), method, path, ts, nonce, body)

    /** [key] may live in Android Keystore: the HMAC runs there and the secret never enters app memory. */
    fun sign(key: Key, method: String, path: String, ts: String, nonce: String, body: ByteArray): String {
        val bodyHash = hex(MessageDigest.getInstance("SHA-256").digest(body))
        val msg = listOf(method.uppercase(), path, ts, nonce, bodyHash).joinToString("\n")
        val mac = Mac.getInstance("HmacSHA256").apply { init(key) }
        return hex(mac.doFinal(msg.toByteArray()))
    }

    fun nonce(): String = hex(ByteArray(16).also { SecureRandom().nextBytes(it) })
}

/** The device secret as a non-exportable HMAC key in Android Keystore: StrongBox when the phone has one,
 *  otherwise the phone's trusted environment (or software keystore on phones with neither). */
object DeviceKey {
    const val ALIAS = "phonesenses.device"
    private fun keystore() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    fun save(secret: String) {
        val entry = KeyStore.SecretKeyEntry(SecretKeySpec(secret.toByteArray(), KeyProperties.KEY_ALGORITHM_HMAC_SHA256))
        fun protection(strongBox: Boolean) = KeyProtection.Builder(KeyProperties.PURPOSE_SIGN)
            .apply { if (strongBox) setIsStrongBoxBacked(true) }.build()
        try {
            keystore().setEntry(ALIAS, entry, protection(strongBox = true))
        } catch (e: Exception) {          // StrongBoxUnavailableException (often wrapped): use the TEE instead
            keystore().setEntry(ALIAS, entry, protection(strongBox = false))
        }
    }

    fun get(): SecretKey? = keystore().getKey(ALIAS, null) as? SecretKey
    fun delete() = keystore().deleteEntry(ALIAS)

    /** "strongbox", "tee", "software" or "unknown": where the key actually lives. */
    fun securityLevel(): String {
        val key = get() ?: return "none"
        val info = SecretKeyFactory.getInstance(key.algorithm, "AndroidKeyStore").getKeySpec(key, KeyInfo::class.java) as KeyInfo
        if (android.os.Build.VERSION.SDK_INT < 31) return if (@Suppress("DEPRECATION") info.isInsideSecureHardware) "tee" else "software"
        return when (info.securityLevel) {
            KeyProperties.SECURITY_LEVEL_STRONGBOX -> "strongbox"
            KeyProperties.SECURITY_LEVEL_TRUSTED_ENVIRONMENT -> "tee"
            KeyProperties.SECURITY_LEVEL_SOFTWARE -> "software"
            else -> "unknown"
        }
    }
}

/** Small settings and the device id. The device secret lives in [DeviceKey], never in these prefs. */
class Store(context: Context) {
    val prefs: SharedPreferences = context.getSharedPreferences("phonesenses", Context.MODE_PRIVATE)
    var lang: String
        get() = prefs.getString("lang", "") ?: ""
        set(v) = prefs.edit().putString("lang", v).apply()
    var deviceId: String?
        get() = prefs.getString("device_id", null)
        set(v) = prefs.edit().putString("device_id", v).apply()
    fun saveDeviceSecret(secret: String) = DeviceKey.save(secret)

    /** The request-signing key. Versions before 0.1.0's release kept the secret in plain prefs: move it into
     *  Keystore once, then erase it here. */
    fun signingKey(): SecretKey? {
        prefs.getString(LEGACY_SECRET, null)?.let { legacy ->
            DeviceKey.save(legacy)
            prefs.edit().remove(LEGACY_SECRET).commit()
        }
        return DeviceKey.get()
    }
    var consented: Boolean
        get() = prefs.getBoolean("consented", false)
        set(v) = prefs.edit().putBoolean("consented", v).apply()
    var simpleMode: Boolean
        get() = prefs.getBoolean("simple_mode", false)
        set(v) = prefs.edit().putBoolean("simple_mode", v).apply()
    /** "Protect me automatically after calls". Off by default; also needs notification access. */
    var autoProtect: Boolean
        get() = prefs.getBoolean("auto_protect", false)
        set(v) = prefs.edit().putBoolean("auto_protect", v).apply()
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

    fun clear() {
        prefs.edit().clear().commit()
        runCatching { DeviceKey.delete() }
    }

    companion object {
        const val LEGACY_SECRET = "device_secret"
    }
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
                val key = store.signingKey() ?: throw ApiError(401, null)
                val ts = (System.currentTimeMillis() / 1000).toString()
                val nonce = Signer.nonce()
                conn.setRequestProperty("X-PS-Device", id)
                conn.setRequestProperty("X-PS-Timestamp", ts)
                conn.setRequestProperty("X-PS-Nonce", nonce)
                conn.setRequestProperty("X-PS-Signature", Signer.sign(key, method, path, ts, nonce, body))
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
