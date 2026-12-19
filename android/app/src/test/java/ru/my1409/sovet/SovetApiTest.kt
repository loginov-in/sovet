package ru.my1409.sovet

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class SovetApiTest {
    private val origin = "https://sovet.my1409.ru"
    private val access = "synthetic-abcdefghijklmnopqrstuvwx"

    @Test fun loginProbeAcceptsOnlyMobileApiAuthenticationChallenge() {
        var response = WireResponse(401, """{"error":"authentication_required"}""")
        val api = SovetApi(origin, Transport { method, url, bearer, body ->
            assertEquals("GET", method)
            assertEquals("$origin/api/v1/mobile/me", url.toString())
            assertNull(bearer)
            assertNull(body)
            response
        })
        api.verifyAvailable()
        response = WireResponse(404, "")
        val missing = assertThrows(ApiFailure::class.java) { api.verifyAvailable() }
        assertEquals(404, missing.code)
        response = WireResponse(401, """{"error":"another_service"}""")
        assertThrows(ApiFailure::class.java) { api.verifyAvailable() }
    }

    @Test fun profileCombinesAllowedOrganizationsAndUsesBearerOnly() {
        var calls = 0
        val api = SovetApi(origin, Transport { method, url, bearer, body ->
            calls++
            assertEquals("GET", method)
            assertEquals("sovet.my1409.ru", url.host)
            assertEquals("/api/v1/mobile/me", url.path)
            assertEquals("page=$calls&limit=50", url.query)
            assertEquals(access, bearer)
            assertNull(body)
            WireResponse(200, if (calls == 1) {
                """{"user":{"id":7,"name":"Участник"},"organizations":[{"id":2,"name":"Студия"}],"next_page":2}"""
            } else {
                """{"user":{"id":7,"name":"Участник"},"organizations":[{"id":3,"name":"Совет"}],"next_page":null}"""
            })
        })
        val profile = api.me(access)
        assertEquals(listOf(Workspace(2, "Студия"), Workspace(3, "Совет")), profile.workspaces)
        assertEquals(2, calls)
    }

    @Test fun registrationUsesServerResultAndCannotTreatClosedDeadlineAsSuccess() {
        var result = WireResponse(409, """{"error":"registration_closed"}""")
        val api = SovetApi(origin, Transport { method, url, bearer, body ->
            assertEquals("PUT", method)
            assertEquals("/api/v1/mobile/organizations/3/events/8/registration", url.path)
            assertEquals(access, bearer)
            assertTrue(JSONObject(body!!).getBoolean("registered"))
            result
        })
        assertEquals("registration_closed", assertThrows(ApiFailure::class.java) {
            api.setRegistration(3, 8, access, true)
        }.error)
        result = WireResponse(200, """{"id":8,"title":"Встреча","description":"Зал","starts_at":"2099-12-21T08:00:00+00:00","registration_until":null,"registered":true,"can_cancel":true,"registration_open":true}""")
        val event = api.setRegistration(3, 8, access, true)
        assertTrue(event.registered)
        assertTrue(event.canCancel)
        assertNull(event.deadline)
    }

    @Test fun taskStateAndLogoutUseDedicatedAuthenticatedMethods() {
        var calls = 0
        val api = SovetApi(origin, Transport { method, url, bearer, body ->
            assertEquals(access, bearer)
            if (calls++ == 0) {
                assertEquals("PUT", method)
                assertEquals("/api/v1/mobile/organizations/3/tasks/5/status", url.path)
                assertEquals("done", JSONObject(body!!).getString("status"))
                WireResponse(200, """{"id":5,"title":"Афиша","description":"","status":"done","due_date":null}""")
            } else {
                assertEquals("DELETE", method)
                assertEquals("/api/v1/mobile/session", url.path)
                assertNull(body)
                WireResponse(204, "")
            }
        })
        assertEquals("done", api.setTaskStatus(3, 5, access, "done").status)
        api.logout(access)
        assertEquals(2, calls)
    }

    @Test fun rejectsInsecureOriginsRedirectsAndInvalidTokenLifetimes() {
        assertThrows(IllegalArgumentException::class.java) {
            SovetApi("http://sovet.my1409.ru", Transport { _, _, _, _ -> error("Do not connect") })
        }
        val api = SovetApi(origin, Transport { _, _, _, _ -> WireResponse(302, "") })
        assertEquals(302, assertThrows(ApiFailure::class.java) { api.me(access) }.code)
        assertFalse(Credential(access, 10).valid(10))
        assertTrue(Credential(access, 11).valid(10))
        assertFalse(Credential("bad token", 11).valid(10))
    }
}
