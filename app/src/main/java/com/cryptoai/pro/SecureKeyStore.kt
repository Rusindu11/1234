package com.cryptoai.pro

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Exchange API keys never touch the WebView or localStorage. They are
 * AES-256-GCM encrypted with a key held in the Android Keystore (hardware
 * backed on most devices) and stored as ciphertext in private SharedPreferences.
 */
object SecureKeyStore {
    private const val PREFS = "cryptoai_secure_keys"
    private const val ALIAS = "cryptoai_keys_v1"

    data class KeyEntry(val key: String, val secret: String, val testnet: Boolean)

    fun get(ctx: Context, exchange: String): KeyEntry? {
        val raw = prefs(ctx).getString("ex.$exchange", null) ?: return null
        val plain = decrypt(raw) ?: return null
        return try {
            val j = JSONObject(plain)
            KeyEntry(j.getString("key"), j.getString("secret"), j.optBoolean("testnet", false))
        } catch (e: Exception) {
            null
        }
    }

    fun save(ctx: Context, exchange: String, key: String, secret: String, testnet: Boolean): Boolean {
        return try {
            val payload = JSONObject()
                .put("key", key.trim())
                .put("secret", secret.trim())
                .put("testnet", testnet)
                .toString()
            prefs(ctx).edit().putString("ex.$exchange", encrypt(payload)).apply()
            true
        } catch (e: Exception) {
            false
        }
    }

    fun clear(ctx: Context, exchange: String) {
        prefs(ctx).edit().remove("ex.$exchange").apply()
    }

    /** JSON consumed by the WebView settings panel. */
    fun status(ctx: Context, exchange: String): String {
        val e = get(ctx, exchange)
        val j = JSONObject()
        if (e == null) {
            j.put("hasKeys", false)
        } else {
            j.put("hasKeys", true)
            j.put("keyPreview", mask(e.key))
            j.put("base", ExchangeApi.baseFor(exchange, e.testnet))
            j.put("testnet", e.testnet)
        }
        return j.toString()
    }

    fun hasKeys(ctx: Context, exchange: String): Boolean = get(ctx, exchange) != null

    private fun prefs(ctx: Context) =
        ctx.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun mask(k: String): String =
        if (k.length <= 8) "••••" + k.takeLast(2) else k.take(4) + "…" + k.takeLast(4)

    private fun secretKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val kpg = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        kpg.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return kpg.generateKey()
    }

    private fun encrypt(plain: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, secretKey())
        val iv = cipher.iv // 12 bytes
        val ct = cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
        // Pack iv || ciphertext (GCM tag appended by doFinal).
        return Base64.encodeToString(iv + ct, Base64.NO_WRAP)
    }

    private fun decrypt(packed: String): String? {
        return try {
            val all = Base64.decode(packed, Base64.NO_WRAP)
            if (all.size <= 12) return null
            val iv = all.copyOfRange(0, 12)
            val ct = all.copyOfRange(12, all.size)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, iv))
            String(cipher.doFinal(ct), Charsets.UTF_8)
        } catch (e: Exception) {
            null
        }
    }
}
