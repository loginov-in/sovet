package ru.my1409.sovet

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

internal data class UiState(
    val loading: Boolean = true,
    val signingIn: Boolean = false,
    val signedIn: Boolean = false,
    val error: String? = null,
    val account: Account? = null,
    val workspace: Workspace? = null,
    val snapshot: Snapshot? = null,
    val selectedEvent: CouncilEvent? = null,
    val selectedTask: Task? = null,
)

internal class SovetViewModel(application: Application) : AndroidViewModel(application) {
    private val api = SovetApi(BuildConfig.SOVET_ORIGIN)
    private val vault = SessionVault(application, BuildConfig.SOVET_ORIGIN)
    private var credential: Credential? = null
    var state by mutableStateOf(UiState())
        private set

    init {
        viewModelScope.launch {
            credential = withContext(Dispatchers.IO) { vault.load() }
            state = UiState(loading = false, signedIn = credential != null)
            if (credential != null) refresh()
        }
    }

    fun startSignIn(launchBrowser: () -> Unit) {
        if (state.loading || state.signingIn || state.signedIn) return
        state = state.copy(signingIn = true, error = null)
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.verifyAvailable() }
                launchBrowser()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                finishSignInError(if (e is ApiFailure && e.error == "api_not_ready")
                    "Мобильный API пока не включён на сервере SOVET." else
                    "Не удалось открыть вход. Проверь подключение и наличие браузера.")
            }
        }
    }

    fun finishSignInError(text: String?) {
        state = state.copy(signingIn = false, error = text)
    }

    fun finishSignIn(value: Credential) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { vault.save(value) }
                credential = value
                state = UiState(loading = false, signedIn = true)
                refresh()
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                finishSignInError("Не удалось сохранить сессию. Попробуй войти ещё раз.")
            }
        }
    }

    fun refresh(preferred: Int? = null) {
        withSession { auth ->
            val account = withContext(Dispatchers.IO) { api.me(auth.token) }
            val org = account.workspaces.find { it.id == (preferred ?: state.workspace?.id ?: vault.workspace()) }
                ?: account.workspaces.firstOrNull()
            val oldOrg = state.workspace
            state = state.copy(account = account, workspace = org,
                snapshot = state.snapshot.takeIf { oldOrg?.id == org?.id },
                selectedEvent = state.selectedEvent.takeIf { oldOrg?.id == org?.id },
                selectedTask = state.selectedTask.takeIf { oldOrg?.id == org?.id })
            if (org == null) return@withSession
            val data = withContext(Dispatchers.IO) {
                vault.setWorkspace(org.id)
                coroutineScope {
                    val upcoming = async { api.events(org.id, auth.token, false) }
                    val mine = async { api.events(org.id, auth.token, true) }
                    val open = async { api.tasks(org.id, auth.token, false) }
                    val done = async { api.tasks(org.id, auth.token, true) }
                    Snapshot(upcoming.await(), mine.await(), open.await(), done.await())
                }
            }
            val eventId = state.selectedEvent?.id
            val taskId = state.selectedTask?.id
            state = state.copy(snapshot = data,
                selectedEvent = (data.upcoming + data.registered).find { it.id == eventId },
                selectedTask = (data.open + data.done).find { it.id == taskId })
        }
    }

    fun show(event: CouncilEvent) { state = state.copy(selectedEvent = event, selectedTask = null, error = null) }
    fun show(task: Task) { state = state.copy(selectedEvent = null, selectedTask = task, error = null) }
    fun closeDetails() { state = state.copy(selectedEvent = null, selectedTask = null, error = null) }
    fun dismissError() { state = state.copy(error = null) }

    fun setRegistration(join: Boolean) {
        withSession { auth ->
            val org = state.workspace ?: return@withSession
            val event = state.selectedEvent ?: return@withSession
            try {
                val updated = withContext(Dispatchers.IO) { api.setRegistration(org.id, event.id, auth.token, join) }
                updateEvent(updated)
            } catch (e: ApiFailure) {
                if (e.code != 409) throw e
                val latest = withContext(Dispatchers.IO) { api.event(org.id, event.id, auth.token) }
                updateEvent(latest)
                state = state.copy(error = if (join) "Запись уже закрыта." else "Отменить запись уже нельзя.")
            }
        }
    }

    private fun updateEvent(event: CouncilEvent) {
        val current = state.snapshot ?: return
        val updatedUpcoming = current.upcoming.map { if (it.id == event.id) event else it }
        val others = current.registered.filter { it.id != event.id }
        val mine = (if (event.registered) others + event else others).sortedByDescending { it.startsAt }
        state = state.copy(snapshot = current.copy(upcoming = updatedUpcoming, registered = mine),
            selectedEvent = state.selectedEvent?.let { if (it.id == event.id) event else it })
    }

    fun setTaskStatus(status: String) {
        withSession { auth ->
            val org = state.workspace ?: return@withSession
            val task = state.selectedTask ?: return@withSession
            val updated = withContext(Dispatchers.IO) { api.setTaskStatus(org.id, task.id, auth.token, status) }
            val current = state.snapshot ?: return@withSession
            val all = (current.open + current.done).filter { it.id != task.id } + updated
            val sorted = all.sortedWith(compareBy<Task> { it.dueDate == null }.thenBy { it.dueDate }.thenBy { it.id })
            state = state.copy(snapshot = current.copy(open = sorted.filter { it.status != "done" },
                done = sorted.filter { it.status == "done" }),
                selectedTask = state.selectedTask?.let { if (it.id == updated.id) updated else it })
        }
    }

    fun onForeground() {
        val active = credential ?: return
        if (!active.valid() && !state.loading) {
            credential = null
            state = UiState(loading = false, error = "Сессия истекла. Войди снова через SOVET ID.")
            // The next successful login overwrites any stale ciphertext.
        }
    }

    fun logout() {
        if (state.loading || !state.signedIn) return
        val previous = credential
        credential = null
        state = UiState()
        viewModelScope.launch {
            var revoked = true
            withContext(Dispatchers.IO) {
                vault.clear()
                if (previous != null && previous.valid()) {
                    try {
                        api.logout(previous.token)
                    } catch (e: ApiFailure) {
                        revoked = e.code == 401
                    } catch (_: Exception) {
                        revoked = false
                    }
                }
            }
            state = UiState(loading = false, error = if (revoked) null else
                "Выход на телефоне выполнен. Сервер не подтвердил отзыв сессии; она истечёт автоматически.")
        }
    }

    private fun withSession(block: suspend (Credential) -> Unit) {
        if (state.loading) return
        val active = credential ?: return
        state = state.copy(loading = true, error = null)
        viewModelScope.launch {
            try {
                if (!active.valid()) throw ApiFailure(401)
                block(active)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiFailure) {
                if (e.code == 401) {
                    credential = null
                    withContext(Dispatchers.IO) { vault.clear() }
                    state = UiState(loading = false, error = "Сессия истекла. Войди снова через SOVET ID.")
                } else {
                    state = state.copy(error = when (e.code) {
                        403, 404 -> "Данные недоступны. Обнови список или выбери другую организацию."
                        429 -> "Слишком много запросов. Попробуй чуть позже."
                        else -> "SOVET не подтвердил запрос. Обнови данные и попробуй снова."
                    })
                }
            } catch (_: Exception) {
                state = state.copy(error = "Не удалось обновить данные. Проверь соединение и попробуй снова.")
            } finally {
                state = state.copy(loading = false)
            }
        }
    }
}
