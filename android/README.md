# SOVET для Android · 0.2.0

Нативный клиент на Kotlin и Jetpack Compose Material 3. Демо-режима и встроенных событий нет. Экран «Сегодня», записи на события, поручения и выбор организации получают данные из Mobile API v1.

## Варианты сборки

- `production`: пакет `ru.my1409.sovet`, адрес `https://sovet.my1409.ru`. Для раздачи нужен подписанный неотладочный APK.
- `staging`: пакет `ru.my1409.sovet.staging`. Адрес можно задать при сборке: `-PsovetStagingHost=ИМЯ_ТЕСТОВОГО_ДОМЕНА`. Если свойство не задано, проверочная сборка обращается к рабочему домену и сообщает, если мобильный API там не включён. Для полноценной проверки входа укажи отдельный тестовый сервер с пустой БД и вымышленными аккаунтами.

Для сборки нужны JDK 17 и Android SDK Platform 35. Минимальный Android — 8.0.

```bash
./gradlew testStagingDebugUnitTest assembleStagingDebug assembleProductionRelease
```

Рабочий unsigned APK: `app/build/outputs/apk/production/release/app-production-release-unsigned.apk`.
Проверочный устанавливаемый APK: `app/build/outputs/apk/staging/debug/app-staging-debug.apk`. Не загружай debug-сборку на публичный сайт.

## Подключить сервер

1. Разверни [PR №19](https://github.com/loginov-in/sovet/pull/19) на отдельном HTTPS-стенде Coolify, не в рабочей БД. Выполни миграции.
2. Установи `MOBILE_AUTH_REDIRECT_URI=https://ИМЯ_ТЕСТОВОГО_ДОМЕНА/mobile/callback`, `MOBILE_ANDROID_PACKAGE=ru.my1409.sovet.staging` и `MOBILE_ANDROID_CERT_SHA256` (SHA-256 отпечаток фактической подписи этого APK, в формате с двоеточиями). Для рабочего приложения используй рабочий домен, другой пакет и доверенный production-сертификат. Проверь публичный файл `/.well-known/assetlinks.json`; он должен отдаваться по HTTPS без перенаправления.
3. Установи APK на Android; проверь, что Android разрешил ему открывать ссылки этого домена. Открой приложение, войди через SOVET ID и пройди MFA, если он включён. Приложение использует браузер и AppAuth, пароль не видит.
4. Проверь выбор организации, загрузку событий, запись, повторный запуск, отмену, смену статуса своего поручения и выход. Отдельно проверь недоступную сеть и истёкшую сессию. При отсутствии сети обновление не выдаётся за успех.
5. Только затем подпиши выпуск своим постоянным ключом, настрой проверенные App Links на рабочем домене, протестируй рабочий запуск на авторизованном тестовом аккаунте и передай подписанный файл проекту страницы `app.sovet.my1409.ru`. Ключ и пароли не должны лежать в исходниках.

Токен хранится в зашифрованном виде с Android Keystore, работает один час и удаляется при выходе. Cookies браузера не переиспользуются мобильным API. Офлайн изменения не отправляются в очередь. Без рабочего API приложение показывает ошибку вместо вымышленных данных.

Документация: [AppAuth Android](https://github.com/openid/AppAuth-Android), [Android App Links](https://developer.android.com/training/app-links/verify-android-applinks), [Material 3](https://developer.android.com/develop/ui/compose/designsystems/material3).

## Сетевой интеграционный тест

`tools/serve_local_fixture.py` поднимает только локальную тестовую копию API на порту 8768. Запускай скрипт с интерпретатором окружения backend и `PYTHONPATH`, указывающим на checkout PR №19. Ему нужен временный каталог с `localhost.crt` и `localhost.key` для TLS с DNS SAN `localhost`. Он создаёт пустую SQLite, вымышленные данные и файл одноразового тестового запуска `token` с часовым токеном; после проверки удали весь временный каталог. В том же окружении запусти Gradle-тест `LocalApiIntegrationTest`, передав пути в `SOVET_LOCAL_TEST_TOKEN_FILE` и `SOVET_LOCAL_TEST_CERTIFICATE`. Доверие к этому сертификату существует только в JVM-тесте и не попадает в APK.
