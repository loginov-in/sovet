package ru.my1409.sovet

import java.io.File
import java.net.URI
import java.security.KeyStore
import java.security.cert.CertificateFactory
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

class LocalApiIntegrationTest {
    @Test fun realApiRoundTripOverTls() {
        val tokenFile = System.getenv("SOVET_LOCAL_TEST_TOKEN_FILE")
        val certificateFile = System.getenv("SOVET_LOCAL_TEST_CERTIFICATE")
        assumeTrue(tokenFile != null && certificateFile != null)
        val token = File(requireNotNull(tokenFile)).readText().trim()
        val certificate = File(requireNotNull(certificateFile)).inputStream().use {
            CertificateFactory.getInstance("X.509").generateCertificate(it)
        }
        val trust = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
            load(null)
            setCertificateEntry("sovet-local-fixture", certificate)
        }
        val managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(trust) }
        val ssl = SSLContext.getInstance("TLS").apply { init(null, managers.trustManagers, null) }
        val original = HttpsURLConnection.getDefaultSSLSocketFactory()
        try {
            // Test trusts only the short-lived loopback fixture certificate.
            HttpsURLConnection.setDefaultSSLSocketFactory(ssl.socketFactory)
            val actual = HttpsTransport()
            val api = SovetApi("https://localhost", Transport { method, url, bearer, body ->
                assertEquals("localhost", url.host)
                actual.request(method, URI("https://localhost:8768" + url.rawPath +
                    (url.rawQuery?.let { "?$it" } ?: "")), bearer, body)
            })
            api.verifyAvailable()
            val org = api.me(token).workspaces.single()
            assertEquals("Тестовая школа", org.name)
            val event = api.events(org.id, token, false).single()
            assertFalse(event.registered)
            assertTrue(api.setRegistration(org.id, event.id, token, true).registered)
            assertEquals(event.id, api.events(org.id, token, true).single().id)
            assertFalse(api.setRegistration(org.id, event.id, token, false).registered)
            assertTrue(api.events(org.id, token, true).isEmpty())
            val task = api.tasks(org.id, token, false).single()
            assertEquals("Проверить сборку", task.title)
            assertEquals("done", api.setTaskStatus(org.id, task.id, token, "done").status)
            assertEquals(task.id, api.tasks(org.id, token, true).single().id)
            api.logout(token)
            assertEquals(401, assertThrows(ApiFailure::class.java) { api.me(token) }.code)
        } finally {
            HttpsURLConnection.setDefaultSSLSocketFactory(original)
        }
    }
}
