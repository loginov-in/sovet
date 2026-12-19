package ru.my1409.sovet

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

internal data class Credential(val token: String, val expiresAt: Long) {
    fun valid(now: Long = System.currentTimeMillis()): Boolean =
        expiresAt > now && token.matches(Regex("[A-Za-z0-9._~-]{32,128}"))
}
internal class SessionVault(context: Context, private val origin: String) {
    private val preferences = context.getSharedPreferences("sovet_private", Context.MODE_PRIVATE)
    private val alias = "sovet-session-v1"
    private val store: KeyStore
        get() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    private fun key(): SecretKey {
        val existing = store.getKey(alias, null) as? SecretKey
        if (existing != null) return existing
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build())
        }.generateKey()
    }

    private fun cipher() = Cipher.getInstance("AES/GCM/NoPadding")
    private fun encode(data: ByteArray) = Base64.encodeToString(data, Base64.NO_WRAP)
    private fun decode(data: String) = Base64.decode(data, Base64.NO_WRAP)

    fun save(credential: Credential) {
        require(credential.valid())
        val encryption = cipher().apply {
            init(Cipher.ENCRYPT_MODE, key())
            updateAAD(origin.toByteArray(Charsets.UTF_8))
        }
        val plaintext = JSONObject().put("access_token", credential.token)
            .put("expires_at", credential.expiresAt).toString().toByteArray(Charsets.UTF_8)
        try {
            val result = encryption.doFinal(plaintext)
            check(preferences.edit().putString("iv", encode(encryption.iv))
                .putString("session", encode(result)).commit())
        } finally {
            plaintext.fill(0)
        }
    }

    fun load(): Credential? {
        val encrypted = preferences.getString("session", null) ?: return null
        return runCatching {
            val iv = decode(checkNotNull(preferences.getString("iv", null)))
            val stored = (store.getKey(alias, null) as? SecretKey) ?: error("No key")
            val decryption = cipher().apply {
                init(Cipher.DECRYPT_MODE, stored, GCMParameterSpec(128, iv))
                updateAAD(origin.toByteArray(Charsets.UTF_8))
            }
            val plaintext = decryption.doFinal(decode(encrypted))
            try {
                val json = JSONObject(String(plaintext, Charsets.UTF_8))
                Credential(json.getString("access_token"), json.getLong("expires_at")).takeIf { it.valid() }
            } finally { plaintext.fill(0) }
        }.getOrNull().also { if (it == null) clear() }
    }

    fun clear() {
        // Removing the key makes any ciphertext left by an interrupted local write unusable.
        runCatching { store.deleteEntry(alias) }
        preferences.edit().remove("session").remove("iv").remove("workspace").apply()
    }

    fun workspace(): Int? = preferences.getInt("workspace", 0).takeIf { it > 0 }
    fun setWorkspace(id: Int) { preferences.edit().putInt("workspace", id).apply() }
}
