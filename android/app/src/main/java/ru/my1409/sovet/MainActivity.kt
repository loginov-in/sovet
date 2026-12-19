package ru.my1409.sovet

import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModelProvider
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import net.openid.appauth.AuthorizationRequest
import net.openid.appauth.AuthorizationResponse
import net.openid.appauth.AuthorizationService
import net.openid.appauth.AuthorizationServiceConfiguration
import net.openid.appauth.ResponseTypeValues

private const val CLIENT_ID = "sovet-android"
private val moscow = ZoneId.of("Europe/Moscow")
private val ru = Locale.forLanguageTag("ru-RU")
private val dateTimeFormat = DateTimeFormatter.ofPattern("d MMMM · HH:mm 'МСК'", ru)
private val dateFormat = DateTimeFormatter.ofPattern("d MMMM", ru)
private fun OffsetDateTime.display() = atZoneSameInstant(moscow).format(dateTimeFormat)

class MainActivity : ComponentActivity() {
    private lateinit var model: SovetViewModel
    private lateinit var service: AuthorizationService
    private val redirectUri = Uri.parse(BuildConfig.SOVET_ORIGIN + "/mobile/callback")
    private val configuration = AuthorizationServiceConfiguration(
        Uri.parse(BuildConfig.SOVET_ORIGIN + "/mobile/authorize"),
        Uri.parse(BuildConfig.SOVET_ORIGIN + "/mobile/token")
    )
    private val browser = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val response = result.data?.let(AuthorizationResponse::fromIntent)
        if (response == null) {
            model.finishSignInError(if (result.resultCode == RESULT_CANCELED) null else "Вход не подтверждён.")
        } else if (response.request.clientId != CLIENT_ID ||
            response.request.redirectUri != redirectUri ||
            response.request.configuration.authorizationEndpoint != configuration.authorizationEndpoint ||
            response.request.configuration.tokenEndpoint != configuration.tokenEndpoint) {
            model.finishSignInError("Не удалось проверить ответ входа. Начни вход заново.")
        } else {
            service.performTokenRequest(response.createTokenExchangeRequest()) { token, _ ->
                val access = token?.accessToken
                val expiry = token?.accessTokenExpirationTime
                if (access != null && expiry != null && token?.tokenType.equals("Bearer", ignoreCase = true) &&
                    Credential(access, expiry).valid()) {
                    model.finishSignIn(Credential(access, expiry))
                } else {
                    model.finishSignInError("SOVET не подтвердил сессию. Начни вход заново.")
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        model = ViewModelProvider(this)[SovetViewModel::class.java]
        service = AuthorizationService(this)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
        )
        setContent {
            MaterialTheme(colorScheme = if (isSystemInDarkTheme()) NightColors else DayColors) {
                val state = model.state
                if (state.signedIn) WorkspaceScreen(model, state)
                else LoginScreen(state, onSignIn = {
                    model.startSignIn {
                        val request = AuthorizationRequest.Builder(configuration, CLIENT_ID, ResponseTypeValues.CODE, redirectUri)
                            .setScope("mobile").setNonce(null).build()
                        check(request.codeVerifierChallengeMethod == "S256")
                        browser.launch(service.getAuthorizationRequestIntent(request))
                    }
                })
            }
        }
    }

    override fun onResume() {
        super.onResume()
        model.onForeground()
    }

    override fun onDestroy() {
        service.dispose()
        super.onDestroy()
    }
}

private val DayColors = lightColorScheme(
    primary = Color(0xFF5542B7), onPrimary = Color.White,
    primaryContainer = Color(0xFFE9E2FF), onPrimaryContainer = Color(0xFF26156B),
    background = Color(0xFFFCF9FF), onBackground = Color(0xFF1D1A25),
    surface = Color(0xFFFCF9FF), onSurface = Color(0xFF1D1A25),
    surfaceVariant = Color(0xFFEDE9F3), onSurfaceVariant = Color(0xFF494450),
    surfaceContainer = Color(0xFFF2EDF8), surfaceContainerHigh = Color(0xFFEDE8F4)
)
private val NightColors = darkColorScheme(
    primary = Color(0xFFCABEFF), onPrimary = Color(0xFF2E1D72),
    primaryContainer = Color(0xFF42308D), onPrimaryContainer = Color(0xFFE9E2FF),
    background = Color(0xFF15121D), onBackground = Color(0xFFE9E3F0),
    surface = Color(0xFF15121D), onSurface = Color(0xFFE9E3F0),
    surfaceVariant = Color(0xFF302A3B), onSurfaceVariant = Color(0xFFD3CADC),
    surfaceContainer = Color(0xFF241E2E), surfaceContainerHigh = Color(0xFF30293B)
)
private enum class Section(val title: String) { TODAY("Сегодня"), EVENTS("События"), TASKS("Поручения") }

@Composable
private fun LoginScreen(state: UiState, onSignIn: () -> Unit) {
    val color = MaterialTheme.colorScheme
    Scaffold(containerColor = color.surface) { insets ->
        LazyColumn(Modifier.fillMaxSize().padding(insets), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp),
            contentPadding = PaddingValues(horizontal = 24.dp, vertical = 42.dp)) {
            block { Wordmark(); Spacer(Modifier.height(20.dp)); PageTitle("Совет школы — под рукой") }
            block { Text("Войди через SOVET ID, чтобы увидеть встречи, свои записи и поручения.",
                style = MaterialTheme.typography.bodyLarge, color = color.onSurfaceVariant) }
            state.error?.let { problem -> block { Problem(problem) } }
            block {
                Button(onClick = onSignIn, enabled = !state.loading && !state.signingIn, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)) {
                    Text(if (state.signingIn) "Открываем вход…" else "Войти через SOVET ID")
                }
                if (state.loading || state.signingIn) LinearProgressIndicator(Modifier.fillMaxWidth())
                Text("Пароль вводится только на сайте SOVET.", style = MaterialTheme.typography.bodySmall, color = color.onSurfaceVariant)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun WorkspaceScreen(model: SovetViewModel, state: UiState) {
    var sectionName by rememberSaveable { mutableStateOf(Section.TODAY.name) }
    val section = Section.valueOf(sectionName)
    var myEvents by rememberSaveable { mutableStateOf(false) }
    var doneTasks by rememberSaveable { mutableStateOf(false) }
    var profile by rememberSaveable { mutableStateOf(false) }
    var cancel by rememberSaveable { mutableStateOf(false) }
    val event = state.selectedEvent
    val task = state.selectedTask
    val data = state.snapshot
    val color = MaterialTheme.colorScheme
    val detail = event != null || task != null || profile
    fun back() {
        if (profile) profile = false
        else if (detail) model.closeDetails()
        else sectionName = Section.TODAY.name
    }
    BackHandler(enabled = detail || section != Section.TODAY) { back() }
    Scaffold(containerColor = color.surface, topBar = {
        Column {
            TopAppBar(
                title = { when {
                    profile -> Text("Профиль")
                    event != null -> Text("Событие")
                    task != null -> Text("Поручение")
                    else -> Wordmark()
                } },
                navigationIcon = { if (detail) IconButton(onClick = { back() }) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, "Назад")
                } },
                actions = {
                    if (!detail) {
                        IconButton(onClick = { model.refresh() }, enabled = !state.loading) { Icon(Icons.Filled.Refresh, "Обновить") }
                        IconButton(onClick = { profile = true }) { Icon(Icons.Filled.Person, "Профиль и организации") }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = color.surface)
            )
            if (!detail) PrimaryTabRow(selectedTabIndex = section.ordinal) {
                Section.entries.forEach { option ->
                    Tab(selected = section == option, onClick = { sectionName = option.name }, text = { Text(option.title) })
                }
            }
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
    }) { insets ->
        key(sectionName, profile, event?.id, task?.id) {
            LazyColumn(Modifier.fillMaxSize().padding(insets), horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(13.dp),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 18.dp, bottom = 24.dp)) {
                state.error?.let { message -> block {
                    Problem(message)
                    if (state.signedIn && !state.loading) TextButton(onClick = { model.refresh() }) { Text("Обновить") }
                } }
                when {
                    profile -> {
                        block { PageTitle(state.account?.name ?: "Твой аккаунт") }
                        block { SectionTitle("Организации") }
                        val list = state.account?.workspaces.orEmpty()
                        if (list.isEmpty()) block { Text("Доступных организаций пока нет.") }
                        list.forEach { org -> block {
                            OutlinedButton(
                                onClick = { if (state.workspace?.id != org.id) model.refresh(org.id); profile = false },
                                enabled = !state.loading, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            ) {
                                if (state.workspace?.id == org.id) {
                                    Icon(Icons.Filled.Check, "Выбрано"); Spacer(Modifier.width(6.dp))
                                }
                                Text(org.name)
                            }
                        } }
                        block { TextButton(onClick = { model.logout() }, enabled = !state.loading) { Text("Выйти из приложения") } }
                    }
                    event != null -> {
                        block { PageTitle(event.title) }
                        if (event.registered) block { Positive("Ты записан") }
                        block { Text(event.startsAt.display(), style = MaterialTheme.typography.titleMedium) }
                        if (event.description.isNotBlank()) block { Text(event.description, style = MaterialTheme.typography.bodyLarge) }
                        if (event.registrationOpen && !event.registered) {
                            block {
                                Text(event.deadline?.let { "Запись до " + it.display() } ?: "Запись открыта до начала события",
                                    color = color.onSurfaceVariant)
                                Button(onClick = { model.setRegistration(true) }, enabled = !state.loading,
                                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Записаться") }
                            }
                        } else if (event.canCancel) {
                            block { TextButton(onClick = { cancel = true }, enabled = !state.loading) { Text("Отменить запись") } }
                        } else if (!event.registered) block { Text("Запись закрыта", color = color.onSurfaceVariant) }
                    }
                    task != null -> {
                        block { PageTitle(task.title) }
                        block { Text(task.dueDate?.let { "Срок: " + it.format(dateFormat) } ?: "Без срока") }
                        if (task.description.isNotBlank()) block { Text(task.description, style = MaterialTheme.typography.bodyLarge) }
                        block { Text(statusLabel(task.status), style = MaterialTheme.typography.titleMedium) }
                        block {
                            Button(onClick = { model.setTaskStatus(if (task.status == "done") "todo" else "done") },
                                enabled = !state.loading, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                                Text(if (task.status == "done") "Вернуть к выполнению" else "Отметить выполненным")
                            }
                            if (task.status == "todo") TextButton(onClick = { model.setTaskStatus("doing") },
                                enabled = !state.loading) { Text("Взять в работу") }
                        }
                    }
                    data == null -> {
                        block { PageTitle(section.title) }
                        block {
                            Text(when {
                                state.loading -> "Загружаем данные SOVET…"
                                state.account?.workspaces?.isEmpty() == true -> "У аккаунта нет доступных организаций. Обратись к организатору совета."
                                else -> "Данные пока недоступны."
                            }, color = color.onSurfaceVariant)
                        }
                    }
                    section == Section.TODAY -> {
                        block { PageTitle("Сегодня"); Text(state.workspace?.name.orEmpty(), color = color.onSurfaceVariant) }
                        block { SectionTitle("Ближайшее событие") }
                        val next = data.upcoming.firstOrNull()
                        if (next == null) block { Text("Ближайших событий нет.") }
                        else block { EventTile(next, primary = true) { model.show(next) } }
                        block {
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                Box(Modifier.weight(1f)) { SectionTitle("Мои поручения") }
                                TextButton(onClick = { sectionName = Section.TASKS.name; doneTasks = false }) { Text("Все поручения") }
                            }
                        }
                        if (data.open.isEmpty()) block { Text("Открытых поручений нет.") }
                        data.open.take(2).forEach { preview -> block { TaskTile(preview) { model.show(preview) } } }
                    }
                    section == Section.EVENTS -> {
                        block { PageTitle("События") }
                        block { Choices("Ближайшие", "Мои записи", myEvents) { myEvents = it } }
                        val list = if (myEvents) data.registered else data.upcoming
                        if (list.isEmpty()) block { Text(if (myEvents) "Ты пока никуда не записан." else "Ближайших событий нет.") }
                        list.forEach { item -> block { EventTile(item, primary = false) { model.show(item) } } }
                    }
                    else -> {
                        block { PageTitle("Мои поручения") }
                        block { Choices("Открытые", "Выполненные", doneTasks) { doneTasks = it } }
                        val list = if (doneTasks) data.done else data.open
                        if (list.isEmpty()) block { Text(if (doneTasks) "Выполненных поручений пока нет." else "Открытых поручений нет.") }
                        list.forEach { item -> block { TaskTile(item) { model.show(item) } } }
                    }
                }
            }
        }
    }
    if (cancel && event != null) {
        AlertDialog(onDismissRequest = { cancel = false }, title = { Text("Отменить запись?") },
            text = { Text("Событие исчезнет из раздела «Мои записи».") },
            confirmButton = { TextButton(onClick = { cancel = false; model.setRegistration(false) }) { Text("Отменить запись") } },
            dismissButton = { TextButton(onClick = { cancel = false }) { Text("Оставить запись") } })
    }
}

private fun statusLabel(value: String) = when (value) {
    "doing" -> "В работе"
    "done" -> "Выполнено"
    else -> "К выполнению"
}

private fun LazyListScope.block(content: @Composable ColumnScope.() -> Unit) {
    item { Column(Modifier.widthIn(max = 610.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp), content = content) }
}

@Composable
private fun Wordmark() {
    Row { Text("sovet", style = MaterialTheme.typography.headlineSmall)
        Text(".", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.headlineSmall) }
}

@Composable
private fun PageTitle(value: String) =
    Text(value, style = MaterialTheme.typography.headlineMedium, modifier = Modifier.semantics { heading() })

@Composable
private fun SectionTitle(value: String) =
    Text(value, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })

@Composable
private fun Problem(value: String) {
    Surface(color = MaterialTheme.colorScheme.errorContainer, contentColor = MaterialTheme.colorScheme.onErrorContainer,
        shape = MaterialTheme.shapes.medium) {
        Text(value, modifier = Modifier.fillMaxWidth().padding(12.dp))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Choices(first: String, second: String, selectedSecond: Boolean, change: (Boolean) -> Unit) {
    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
        listOf(first, second).forEachIndexed { index, label ->
            SegmentedButton(shape = SegmentedButtonDefaults.itemShape(index, 2), onClick = { change(index == 1) },
                selected = (index == 1) == selectedSecond, label = { Text(label) })
        }
    }
}

@Composable
private fun Positive(value: String) {
    val dark = isSystemInDarkTheme()
    Surface(color = if (dark) Color(0xFF234A32) else Color(0xFFD9F2DF), contentColor = if (dark) Color(0xFFB2EDBD) else Color(0xFF154C2A),
        shape = MaterialTheme.shapes.medium) {
        Row(Modifier.padding(horizontal = 10.dp, vertical = 7.dp), horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.Check, null, Modifier.size(18.dp))
            Text(value, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun EventTile(event: CouncilEvent, primary: Boolean, onClick: () -> Unit) {
    val color = MaterialTheme.colorScheme
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = if (primary) color.primaryContainer else color.surfaceContainer,
            contentColor = if (primary) color.onPrimaryContainer else color.onSurface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                Icon(Icons.Filled.DateRange, null, tint = color.primary)
                Column(Modifier.weight(1f)) {
                    Text(event.title, style = MaterialTheme.typography.titleMedium)
                    Text(event.startsAt.display(), style = MaterialTheme.typography.bodyMedium)
                }
                if (!primary) Icon(Icons.AutoMirrored.Filled.ArrowForward, null, Modifier.size(18.dp))
            }
            if (event.registered) Positive("Ты записан")
            if (primary) { HorizontalDivider(); Text("Открыть событие", color = color.primary) }
        }
    }
}

@Composable
private fun TaskTile(task: Task, onClick: () -> Unit) {
    val color = MaterialTheme.colorScheme
    Card(onClick = onClick, modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = color.surfaceContainer)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Column(Modifier.weight(1f)) {
                Text(task.title, style = MaterialTheme.typography.titleSmall)
                Text(task.dueDate?.let { "До " + it.format(dateFormat) } ?: "Без срока",
                    style = MaterialTheme.typography.bodyMedium, color = color.onSurfaceVariant)
            }
            Icon(Icons.AutoMirrored.Filled.ArrowForward, null, Modifier.size(18.dp), tint = color.onSurfaceVariant)
        }
    }
}
