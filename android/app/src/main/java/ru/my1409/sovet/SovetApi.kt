package ru.my1409.sovet

import java.io.IOException
import java.net.URI
import java.time.LocalDate
import java.time.OffsetDateTime
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject

internal data class Workspace(val id: Int, val name: String)
internal data class Account(val id: Int, val name: String, val workspaces: List<Workspace>)
internal data class CouncilEvent(
    val id: Int, val title: String, val description: String, val startsAt: OffsetDateTime,
    val deadline: OffsetDateTime?, val registrationOpen: Boolean, val registered: Boolean,
    val canCancel: Boolean
)
internal data class Task(
    val id: Int, val title: String, val description: String, val status: String, val dueDate: LocalDate?
)
internal data class Snapshot(
    val upcoming: List<CouncilEvent>, val registered: List<CouncilEvent>,
    val open: List<Task>, val done: List<Task>
)
internal class ApiFailure(val code: Int, val error: String = "") : IOException()
internal data class WireResponse(val code: Int, val body: String)
internal fun interface Transport {
    fun request(method: String, url: URI, bearer: String?, body: String?): WireResponse
}
internal class HttpsTransport : Transport {
    override fun request(method: String, url: URI, bearer: String?, body: String?): WireResponse {
        require(url.scheme == "https")
        val connection = url.toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 8_000
            connection.readTimeout = 12_000
            connection.useCaches = false
            connection.requestMethod = method
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Cache-Control", "no-store")
            if (bearer != null) connection.setRequestProperty("Authorization", "Bearer $bearer")
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                val bytes = body.toByteArray(Charsets.UTF_8)
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.outputStream.use { it.write(bytes) }
            }
            val code = connection.responseCode
            if (code in 300..399 || code == 204) return WireResponse(code, "")
            val stream = if (code >= 400) connection.errorStream else connection.inputStream
            val data = stream?.use {
                val out = java.io.ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                while (true) {
                    val count = it.read(buffer)
                    if (count < 0) break
                    if (out.size() + count > 2_000_000) throw IOException("Response too large")
                    out.write(buffer, 0, count)
                }
                out.toString("UTF-8")
            }.orEmpty()
            return WireResponse(code, data)
        } finally {
            connection.disconnect()
        }
    }
}

internal class SovetApi(origin: String, private val transport: Transport = HttpsTransport()) {
    private val base = URI(origin).also {
        require(it.scheme == "https" && it.host != null && it.userInfo == null && it.rawPath.isNullOrEmpty()
            && it.rawFragment == null && it.rawQuery == null && it.port == -1)
    }
    private fun endpoint(path: String) = base.resolve("/api/v1/mobile$path")

    fun verifyAvailable() {
        val response = transport.request("GET", endpoint("/me"), null, null)
        if (response.code != 401 ||
            runCatching { JSONObject(response.body).optString("error") }.getOrNull() != "authentication_required") {
            throw ApiFailure(response.code, "api_not_ready")
        }
    }

    private fun call(path: String, access: String, method: String = "GET", json: JSONObject? = null): JSONObject {
        val response = transport.request(method, endpoint(path), access, json?.toString())
        if (response.code !in 200..299) {
            throw ApiFailure(response.code, runCatching { JSONObject(response.body).optString("error") }.getOrDefault(""))
        }
        return if (response.code == 204) JSONObject() else JSONObject(response.body)
    }

    private fun paginated(get: (Int) -> JSONObject, key: String, receive: (JSONObject) -> Unit) {
        for (page in 1..100) {
            val payload = get(page)
            val array = payload.getJSONArray(key)
            for (index in 0 until array.length()) receive(array.getJSONObject(index))
            if (payload.isNull("next_page")) return
            check(payload.getInt("next_page") == page + 1)
        }
        throw IOException("Too many results")
    }

    fun me(access: String): Account {
        val workspaces = mutableListOf<Workspace>()
        var first: JSONObject? = null
        paginated({ page -> call("/me?page=$page&limit=50", access).also { if (first == null) first = it } }, "organizations") {
            workspaces.add(Workspace(it.getInt("id"), it.getString("name")))
        }
        val user = checkNotNull(first).getJSONObject("user")
        return Account(user.getInt("id"), user.getString("name"), workspaces.toList())
    }

    fun events(org: Int, access: String, mine: Boolean): List<CouncilEvent> = buildList {
        val kind = if (mine) "mine" else "upcoming"
        paginated({ page -> call("/organizations/$org/events?filter=$kind&page=$page&limit=50", access) }, "items") {
            add(event(it))
        }
    }

    fun tasks(org: Int, access: String, done: Boolean): List<Task> = buildList {
        val kind = if (done) "done" else "open"
        paginated({ page -> call("/organizations/$org/tasks?filter=$kind&page=$page&limit=50", access) }, "items") {
            add(task(it))
        }
    }

    fun event(org: Int, id: Int, access: String) = event(call("/organizations/$org/events/$id", access))
    fun task(org: Int, id: Int, access: String) = task(call("/organizations/$org/tasks/$id", access))
    fun setRegistration(org: Int, id: Int, access: String, joining: Boolean) =
        event(call("/organizations/$org/events/$id/registration", access, "PUT", JSONObject().put("registered", joining)))
    fun setTaskStatus(org: Int, id: Int, access: String, status: String): Task {
        require(status in setOf("todo", "doing", "done"))
        return task(call("/organizations/$org/tasks/$id/status", access, "PUT", JSONObject().put("status", status)))
    }
    fun logout(access: String) = call("/session", access, "DELETE")
}
private fun JSONObject.nullable(name: String): String? = if (isNull(name)) null else getString(name)
private fun event(row: JSONObject) = CouncilEvent(
    row.getInt("id"), row.getString("title"), row.getString("description"),
    OffsetDateTime.parse(row.getString("starts_at")), row.nullable("registration_until")?.let(OffsetDateTime::parse),
    row.getBoolean("registration_open"), row.getBoolean("registered"), row.getBoolean("can_cancel")
)
private fun task(row: JSONObject) = Task(
    row.getInt("id"), row.getString("title"), row.getString("description"),
    row.getString("status"), row.nullable("due_date")?.let(LocalDate::parse)
)
