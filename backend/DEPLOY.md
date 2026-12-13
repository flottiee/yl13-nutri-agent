# Развёртывание Nutri Agent на домашнем сервере

Compose собирает React через Node и запускает один FastAPI-процесс с
Python 3.12 и энкодером Hashing. FastAPI раздаёт frontend и API на одном origin. Лимиты контейнера по умолчанию составляют 1 CPU и 768 МиБ памяти.
PostgreSQL, Redis и отдельный контейнер поиска для этого этапа не нужны.
Данные диалогов хранятся в SQLite на локальном Docker volume.

## Настройка Яндекс ID

1. Создайте [приложение для авторизации](https://oauth.yandex.ru/client/new/id/).
   Укажите данные сервиса и контактную почту. Выберите веб-сервисы.
2. Укажите точный Redirect URI `https://nutri.flottiee.bond/auth/callback`.
   Для разработки используйте отдельное приложение и
   `http://127.0.0.1:8000/auth/callback`, если консоль разрешает loopback.
   Если требуется HTTPS, используйте отдельный HTTPS-домен разработки и прокси.
3. Выберите только `login:info`. Почта, аватар, телефон, дата рождения и
   другие API не нужны. Скопируйте Client ID в .env, секрет в закрытый файл.
   См. [регистрацию](https://yandex.ru/dev/id/doc/ru/register-auth),
   [код и PKCE](https://yandex.ru/dev/id/doc/ru/codes/code-url),
   [профиль](https://yandex.ru/dev/id/doc/ru/user-information).

## Локальный запуск без Compose

Установите зависимости по [README](README.md). Для тестов pytest ключи не
нужны. Для настоящего входа создайте .env из .env.example и замените значения.

```dotenv
PUBLIC_ORIGIN=http://127.0.0.1:8000
FRONTEND_URL=http://127.0.0.1:8000
YANDEX_REDIRECT_URI=http://127.0.0.1:8000/auth/callback
YANDEX_CLIENT_ID=
YANDEX_CLIENT_SECRET_FILE=.secrets/yandex_client_secret
CORS_ORIGINS=
SESSION_TTL_SECONDS=604800
```

Заполните ID и создайте файл секрета с правами 0600 в каталоге 0700.
Напрямую Python также читает YANDEX_CLIENT_SECRET, файл приоритетнее.
Используйте один origin и одно имя хоста. HTTP разрешён на loopback.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000 --no-access-log
```

Откройте `http://127.0.0.1:8000/`. Для Vite с горячей перезагрузкой см.
[запуск frontend](../frontend/README.md).


## Первый запуск Compose

На Ubuntu с Docker Compose v2 откройте checkout репозитория в отдельном
каталоге. Команды запускаются из его корня.

```sh
cp -n .env.example .env
install -d -m 0700 .secrets
# Внесите YANDEX_CLIENT_ID в .env и секрет в .secrets/yandex_client_secret.
# Для LLM_MODE=live внесите ключ провайдера в .secrets/openai_api_key.
# При обновлении удалите HTTP origins разработки из production .env.
(
  umask 077
  test -e .secrets/api_password || openssl rand -hex 32 > .secrets/api_password
  test -e .secrets/openai_api_key || touch .secrets/openai_api_key
)
chmod 0444 .secrets/api_password .secrets/openai_api_key .secrets/yandex_client_secret
docker compose config -q
docker compose up -d --build --wait --wait-timeout 120
docker compose ps
```

Имя пользователя по умолчанию — `team`. Пароль лежит в
`.secrets/api_password`. Docker Compose монтирует три файла как secrets
в `/run/secrets`. Режим `0700` закрывает каталог на хосте, а право чтения
файлов нужно непривилегированному пользователю UID 10001 внутри контейнера.
В production Compose по умолчанию использует `LLM_MODE=live`. Запуск с
пустым файлом ключа завершится ошибкой. Укажите согласованный `OPENAI_MODEL`
и `OPENAI_BASE_URL` (базовый HTTPS URL Chat Completions, без
`/chat/completions`). Значения по умолчанию — `gpt-4o-mini` и
`https://api.openai.com/v1`. При подготовке закрытого стенда задайте
`LLM_MODE=offline` и оставьте пустой файл ключа. Для прямого запуска Python
без `LLM_MODE` сохраняется выбор по наличию ключа. `.env` содержит параметры
конфигурации, ключ хранится в `.secrets/openai_api_key`.

Для Yandex AI Studio положите в тот же файл секретную часть API-ключа
сервисного аккаунта. Для теста с YandexGPT Pro 5.1 укажите в `.env`:

```dotenv
OPENAI_BASE_URL=https://ai.api.cloud.yandex.net/v1
OPENAI_PROJECT=<ID каталога>
OPENAI_MODEL=gpt://<ID каталога>/yandexgpt-5.1
```

Проект передаётся как ID каталога. Для этого адреса клиент запрашивает
отключение логирования содержимого на стороне AI Studio. Оставьте
`LLM_MODE=offline` до установки ключа. Затем включите `live` и проверьте
доступ к выбранной модели. [Базовый запрос](https://aistudio.yandex.ru/ru/docs/ai-studio/operations/generation/completions-basic)

После правки `.env` или секрета выполните
`docker compose up -d --force-recreate --wait --wait-timeout 120 api`
в том же Compose-проекте. В логах запуска проверьте `LLM enabled model=…`.
Это подтверждает выбор клиента при старте. Вызовы подтверждаются ответом и
по строкам `LLM tokens input=… output=…`, если провайдер возвращает `usage`.
Оба агента используют существующий клиент с пределом 800 выходных токенов
на вызов и без повторов SDK. Запрос имеет общий дедлайн 20 с по умолчанию.
Ошибки провайдера и таймаут возвращают 502 и 504 соответственно.

Проверка с хоста. Вторая команда запросит пароль интерактивно.

```sh
curl -fsS http://127.0.0.1:18083/api/health
curl -fsS --user team -H "Host: nutri.flottiee.bond" http://127.0.0.1:18083/openapi.json >/dev/null
```

Порт хоста по умолчанию — `127.0.0.1:18083`. Он выбран отдельно от порта
`18082` существующего тестового запуска. Для локального доступа с другого
компьютера можно пробросить этот порт через SSH. При подключении домена
`https://nutri.flottiee.bond` укажите этот loopback-адрес как upstream для
HTTPS-прокси или коннектора, запущенного на хосте. Если прокси работает
в контейнере, подключите его к сети Compose и используйте `http://api:8000`
в качестве upstream. Сохраните заголовок `Authorization`. Будущий frontend
может использовать относительные пути `/api/…` на том же домене.

## Доступ и лимиты

- Направляйте /auth/* и /api/* на API без изменения пути и query.
  Передавайте исходный Host (с нестандартным портом), Authorization, Origin,
  Cookie, X-CSRF-Token и все отдельные Set-Cookie. Отклоняйте неизвестные
  хосты, перенаправляйте HTTP на HTTPS до приложения, включите HSTS.
  Отключите кэширование и запись query, заголовков, тел и ответов в логи,
  включая CDN, трассировку и ошибки прокси. Особенно важен /auth/callback.
  Не доверяйте входящим от клиента Forwarded и X-Forwarded-*.
- В Compose только GET /api/health и CORS preflight открыты без Basic.
  Командный пароль защищает стенд, личность подтверждает только Яндекс.
  Для публичного запуска без общей команды потребуется отдельное решение
  о снятии этого барьера. Не публикуйте порт контейнера напрямую.
- API_REQUESTS_PER_MINUTE от 1 до 10000, по умолчанию 60. Скользящая минута
  общая для авторизованного API. Вход, callback, анонимные запросы и ошибки
  Basic имеют отдельные лимиты по IP, me и logout по аккаунту. При 429
  учитывайте Retry-After. Счётчики в памяти процесса, запускайте один worker.
  За прокси без настройки доверенного IP клиенты могут разделять лимит.
- CORS_ORIGINS дополняет PUBLIC_ORIGIN и FRONTEND_URL точными доверенными
  адресами через запятую. В production только HTTPS. Предпочтителен один
  origin, для разных сайтов SameSite=Lax не подходит. Все разрешённые
  origins могут читать личные данные и CSRF. Не разрешайте чужие сайты.
- На HTTPS cookie __Host-nutri имеет Secure, HttpOnly, SameSite=Lax и Path=/,
  без Domain. Secure задаётся по PUBLIC_ORIGIN. Локально по HTTP имя nutri_local.
  SESSION_TTL_SECONDS от 60 до 2592000, по умолчанию 7 дней без продления.
  Ротация отзывает прежнюю сессию браузера. Выход не завершает вход в Яндекс.
  Удаление cookie само по себе не отзывает сессию на сервере.

## Хранилище, обновление и диагностика

| Volume | Путь в контейнере | Содержимое |
| --- | --- | --- |
| `user_data` | `/var/lib/nutri` | Диалоги, пары реплик с источниками, аккаунты, сессии, профиль, предложения и результаты действий |
| `rag_index` | `/app/rag/data/cache` | Кэш эмбеддингов. Исходный корпус лежит в образе, кэш перестраивается при изменении чанков |

Данные сохраняются при пересоздании контейнера с тем же Compose-проектом.
Для штатных обновлений сохраняйте volumes. Диалоги из ранее запущенного
варианта с хранением в оперативной памяти автоматически не переносятся.

```sh
git pull --ff-only
docker compose up -d --build --wait --wait-timeout 120
docker compose ps
docker compose logs --tail=80 api
curl -fsS http://127.0.0.1:18083/api/health
```

`restart: unless-stopped` перезапускает контейнер после выхода процесса и
при старте Docker, если контейнер не был остановлен вручную. Healthcheck
показывает статус приложения. Docker Compose сам не перезапускает контейнер
только из-за статуса `unhealthy`.

## Обновление базы и внешние сервисы

Перед первым обновлением прежней базы сделайте резервную копию штатным
SQLite backup или при остановленном сервисе. Защитите файл и копии
как персональные данные. Миграция при старте выполняется в транзакции.
Повторный запуск проверяет наличие таблиц и столбцов. При откате восстановите
копию в отдельный volume, сохранив текущую БД. Предыдущий код не поддерживает
аккаунты и не должен обслуживать новую БД.

Для работающего проекта `nutri-agent-stage2` пример онлайн-копирования и
проверки целостности:

```sh
(
  set -eu
  umask 077
  mkdir -p backups
  backup="backups/nutri-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
  docker compose -p nutri-agent-stage2 exec -T api python - > "${backup}.partial" <<'PY'
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as work:
    target = Path(work) / "backup.sqlite3"
    source = Path(os.environ["DATABASE_PATH"]).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source, uri=True)) as live:
        with closing(sqlite3.connect(target)) as backup:
            live.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise SystemExit("SQLite backup integrity check failed")
    with target.open("rb") as copy:
        shutil.copyfileobj(copy, sys.stdout.buffer)
PY
  mv "${backup}.partial" "$backup"
)
```

- users хранит UUID, уникальный id из ответа Яндекса и время создания.
  sessions хранит SHA-256 случайного 256-битного ключа, user_id и срок.
  Время в этих таблицах задаётся в секундах Unix. Отзыв удаляет строку.
- oauth_states хранит хеши state и верификатора PKCE на 5 минут.
  used_codes содержит HMAC кода на час против повтора. Просроченные строки
  очищаются при следующем начале входа. Токены Яндекса не сохраняются.
- В dialogs и profile добавляется внешний ключ user_id. Старые owner
  и данные сохраняются. У всех анонимных записей user_id остаётся NULL,
  они недоступны через API даже со старой cookie. Автопривязки нет.
  exchanges, memory и actions, включая заказы, принадлежат аккаунту через
  dialog_id. Отдельной таблицы настроек нет. Предпочтения хранятся в profile.
  Прерванные заказы аккаунтов переходят из processing в unknown без повтора.

`MCP_URL` — фиксированный адрес доверенного каталога внутри доступной
контейнеру сети. Пустое значение оставляет работу RAG и профиля доступной.
`MCP_TIMEOUT_SECONDS` по умолчанию 5. `AGENT_MAX_STEPS` — 1 или 2.
Для учебного сервера и проверки протокола см. [контракт](INTEGRATIONS.md).

Для контейнерной проверки используйте из корня проекта
`.venv/bin/python backend/tests/docker_smoke.py`. Нужны запущенный Docker
и Compose. Скрипт собирает образ, использует одноразовый проект и временные
секреты, затем проверяет `health`, PDF, офлайн-ответ и сохранность сессии,
истории и памяти после пересоздания контейнера. Тестовая сессия создаётся
в одноразовой БД. Для проверки реального OAuth используйте сценарий ниже.

## Домашний сервер и HTTPS

Для интеграционной версии корневой маршрут и assets должны доходить до того
же upstream, что и API и OAuth. Используйте существующий Compose-проект
`nutri-agent-stage2` при обновлении его томов. Выполните онлайн-копию SQLite
из предыдущего раздела. Задайте настройки в `.env`:

```dotenv
NUTRI_BIND_HOST=127.0.0.1
NUTRI_PORT=18083
PUBLIC_ORIGIN=https://nutri.flottiee.bond
FRONTEND_URL=https://nutri.flottiee.bond
YANDEX_REDIRECT_URI=https://nutri.flottiee.bond/auth/callback
LLM_MODE=live
```

Из каталога интеграционной версии с настроенными секретами:

```sh
docker compose -p nutri-agent-stage2 config -q
docker compose -p nutri-agent-stage2 up -d --build --wait --wait-timeout 120
docker compose -p nutri-agent-stage2 ps
curl -fsS http://127.0.0.1:18083/api/health
curl -fsS -u team -H 'Host: nutri.flottiee.bond' http://127.0.0.1:18083/ >/dev/null
```

HTTPS-прокси направляет весь домен на `http://127.0.0.1:18083`, сохраняя
`Host: nutri.flottiee.bond`. Зарегистрируйте точный callback в Яндекс ID.
Каталог подключается только при наличии адреса командного MCP-сервера
в `MCP_URL`. Ошибка каталога отображается в чате. Адрес внутри Compose
должен быть достижим из API-контейнера.


Для текущего развёртывания используйте каталог
`/srv/storage/services/nutri-agent-stage2` и явное имя проекта
`nutri-agent-stage2` во всех командах Compose. Предыдущий контейнер на
Tailscale-порту 18082 использует отдельное развёртывание.

В зоне Cloudflare добавьте опубликованный hostname `nutri.flottiee.bond`
в согласованном туннеле с origin `http://127.0.0.1:18083`, если коннектор
работает на самом Ubuntu-хосте. При ручном управлении DNS запись —
`CNAME nutri → <UUID-туннеля>.cfargotunnel.com`, Proxy status — Proxied,
TTL — Auto. Для маршрута через панель Cloudflare запись создаётся автоматически.
UUID можно указать после выбора туннеля. При коннекторе на другом хосте
сначала согласуйте существующий защищённый маршрут к loopback. Не публикуйте
18083 в Интернет. [Маршрутизация Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/concepts/routing/)

Если на Ubuntu нет подходящего коннектора, создайте отдельный управляемый
туннель Nutri в панели Cloudflare. Добавьте публичный hostname
`nutri.flottiee.bond` с адресом origin `http://api:8000`. Сохраните токен
через защищённый редактор в `.secrets/cloudflare_tunnel_token` на Ubuntu.
Каталог `.secrets` должен иметь права 0700. Коннектор подключается к
выделенной сети Compose и обращается к сервису по имени `api`.

```sh
cd /srv/storage/services/nutri-agent-stage2
chmod 0444 .secrets/cloudflare_tunnel_token
docker run -d --name nutri-cloudflared --restart unless-stopped \
  --network nutri-agent-stage2_default \
  --mount "type=bind,src=$PWD/.secrets/cloudflare_tunnel_token,dst=/run/secrets/tunnel_token,readonly" \
  cloudflare/cloudflared:latest tunnel --no-autoupdate run --token-file /run/secrets/tunnel_token
```

[Параметр token-file](https://developers.cloudflare.com/tunnel/reference/run-parameters/)

На выделенном маршруте сохраните Host `nutri.flottiee.bond` и настройки из
раздела «Доступ и лимиты». Прокси должен устанавливать собственный
`X-Forwarded-Proto: https` и отбрасывать клиентские forwarded-заголовки.
Для дополнительного Nginx перед origin подходит `proxy_read_timeout 60s`
при текущем дедлайне 20 с. Само приложение определяет origin и защищённость
cookie по `PUBLIC_ORIGIN`. Убедитесь, что CDN не кэширует API и что
логи прокси и CDN не сохраняют query callback. Сначала подтвердите статус
TLS, Basic и OAuth на одном hostname.

```sh
cd /srv/storage/services/nutri-agent-stage2
docker compose -p nutri-agent-stage2 config -q
docker compose -p nutri-agent-stage2 up -d --build --wait --wait-timeout 120
docker compose -p nutri-agent-stage2 ps
docker compose -p nutri-agent-stage2 logs --tail=80 api
docker stats --no-stream nutri-agent-stage2-api-1
curl -fsS http://127.0.0.1:18083/api/health
curl -fsS https://nutri.flottiee.bond/api/health
```

Для обновления перенесите актуальные файлы сборки в тот же каталог, сохранив
`.env`, `.secrets` и оба тома. Перед обновлением с изменением SQLite сделайте
проверенную резервную копию. Затем повторите команды выше. До публикации кода
на Git используйте передачу файлов по SSH. При переносе архива сохраните
доступ на чтение к исходникам и RAG у UID 10001 внутри образа, например
режимы 0644 для файлов исходников и 0755 для их каталогов.

## Проверка LLM после публикации

После реального входа отправьте три запроса в режиме live с вымышленными
данными. Подходящие формулировки — «Составь план тренировок дома»,
«Составь рацион на день» и «План тренировок и рацион на неделю». Для
комбинированного запроса ожидаются ответы обоих специалистов и два
успешных вызова в логах. Проверьте непустые источники и откройте PDF.
При отключённом MCP запрос «Найди продукт овёс» должен сообщить, что
каталог недоступен. Контракт работы из браузера см. в [API.md](API.md).

## Ручная проверка с настоящим Яндекс ID

1. Проверьте зарегистрированный адрес, TLS и фильтрацию логов. Откройте
   /auth/me в чистом профиле. После Basic ожидается 401 без личной сессии.
2. Перейдите на /auth/login. Откажитесь, проверьте отсутствие новой сессии.
   Повторите вход с аккаунтом A и согласием. Проверьте редирект, атрибуты
   cookie, отсутствие токенов в URL frontend и ответ /auth/me.
3. Создайте диалог, отправьте вопрос о питании, откройте PDF. Сохраните
   факт через подтверждение. При подключённом учебном MCP создайте
   предложение заказа, оставьте его неподтверждённым.
4. В другом браузере войдите как B. Проверьте пустой список и 404 по
   адресам истории, памяти и подтверждения A. Проверьте 403 без CSRF.
5. Войдите как A на втором устройстве и после очистки cookies на первом.
   Сверьте UUID, историю, память и заказ. Подтвердите учебный заказ один раз.
6. Выйдите в одном браузере. В нём /auth/me должен вернуть 401, во втором
   сохранить 200. Проверьте истечение TTL на тестовом стенде.
7. Повторите callback через историю браузера, проверьте отказ. Начните
   новый вход, подождите более 5 минут, проверьте истечение state.
   Проверьте отсутствие кода, токенов, cookie и персональных данных в логах.
