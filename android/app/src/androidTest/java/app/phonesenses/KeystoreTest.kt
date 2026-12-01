package app.phonesenses

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class KeystoreTest {
    private val store = Store(InstrumentationRegistry.getInstrumentation().targetContext)
    private val secret = "ab".repeat(32)          // the backend's device secrets are 64 hex characters
    private fun sig(key: java.security.Key) = Signer.sign(key, "GET", "/v1/family", "1796000000", "n", ByteArray(0))

    @Test
    fun legacySecretMovesIntoKeystoreAndLeavesPrefs() {
        store.clear()
        store.prefs.edit().putString(Store.LEGACY_SECRET, secret).commit()   // what older builds saved
        val key = store.signingKey()
        assertNotNull(key)
        assertFalse(store.prefs.contains(Store.LEGACY_SECRET))
        assertFalse(store.prefs.all.values.any { it.toString().contains(secret) })
        assertNull("the key must not be exportable", key!!.encoded)
        assertEquals(Signer.sign(secret, "GET", "/v1/family", "1796000000", "n", ByteArray(0)), sig(key))
        val level = DeviceKey.securityLevel()
        Log.i("PhoneSenses", "device key security level: $level")
        assertTrue(level in setOf("strongbox", "tee", "software", "unknown"))
    }

    @Test
    fun signInStoresTheSecretOnlyInKeystore() {
        store.clear()
        store.saveDeviceSecret(secret)
        assertFalse(store.prefs.all.values.any { it.toString().contains(secret) })
        assertEquals(Signer.sign(secret, "GET", "/v1/family", "1796000000", "n", ByteArray(0)), sig(store.signingKey()!!))
        store.clear()
        assertNull(store.signingKey())
    }
}
