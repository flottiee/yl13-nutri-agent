# Развёртывание Nutri Agent на домашнем сервере

Compose собирает React через Node и запускает один FastAPI-процесс с
Python 3.12 и энкодером Hashing. FastAPI раздаёт frontend и API на одном origin. Лимиты контейнера по умолчанию составляют 1 CPU и 768 МиБ памяти.
PostgreSQL, Redis и отдельный контейнер поиска для этого этапа не нужны.
Данные диалогов хранятся в SQLite на локальном Docker volume.

## Настройка Яндекс ID

1. Создайте [приложение для авторизации](https://oauth.yandex.ru/client/new/id/).
   Укажите данные сервиса и контактную почту. Выберите веб-сервисы.
2. Укажите точный Redirect URI `https://flottiee-server.tail5d1467.ts.net/auth/callback`.
   Для разработки используйте отдельное приложение и
   `http://127.0.0.1:8000/auth/callback`, если консоль разрешает loopback.
   Локальный Compose из примера использует порт 18083, поэтому его callback —
   `http://127.0.0.1:18083/auth/callback`. Если требуется HTTPS, используйте
   отдельный HTTPS-домен разработки и прокси.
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
# Для публичного HTTPS-сервера задайте его PUBLIC_ORIGIN, FRONTEND_URL и callback.
# Выберите LLM_MODE=live и провайдера явно, если требуется генерация.
(
  umask 077
  test -e .secrets/openai_api_key || touch .secrets/openai_api_key
)
chmod 0444 .secrets/openai_api_key .secrets/yandex_client_secret
docker compose config -q
docker compose up -d --build --wait --wait-timeout 120
docker compose ps
```

В публичном Compose `REQUIRE_API_AUTH=false`. Docker Compose монтирует
секрет Яндекс ID и файл ключа LLM в `/run/secrets`.
Режим `0700` закрывает каталог на хосте, а право чтения
файлов нужно непривилегированному пользователю UID 10001 внутри контейнера.
В `.env.example` задан локальный офлайн-режим. Compose использует `live`,
если переменная `LLM_MODE` отсутствует. Запуск в `live` с пустым файлом
ключа завершится ошибкой. Укажите согласованный `OPENAI_MODEL`
и `OPENAI_BASE_URL` (базовый HTTPS URL Chat Completions, без
`/chat/completions`). Значения по умолчанию — `gpt-4o-mini` и
`https://api.openai.com/v1`. При подготовке закрытого стенда задайте
`LLM_MODE=offline` и оставьте пустой файл ключа. Для прямого запуска Python
без `LLM_MODE` сохраняется выбор по наличию ключа. `.env` содержит параметры
конфигурации, ключ хранится в `.secrets/openai_api_key`.

Для отдельного тестового проекта с Basic создайте пароль и подключите
`compose.basic.yaml` после базового файла. Используйте те же два файла во
всех Compose-командах этого стенда. Пользователь по умолчанию — `team`.

```sh
(
  umask 077
  test -e .secrets/api_password || openssl rand -hex 32 > .secrets/api_password
)
chmod 0444 .secrets/api_password
NUTRI_PORT=18084 docker compose -p nutri-agent-gated -f compose.yaml -f compose.basic.yaml \
  up -d --build --wait --wait-timeout 120
```

Для прямого запуска Python включите `REQUIRE_API_AUTH=true` и задайте
`API_PASSWORD_FILE` или `API_PASSWORD` длиной от 24 символов. При
`REQUIRE_API_AUTH=false` приложение не читает пароль.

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
Оба агента используют общий клиент. Для обычной консультации предел составляет
800 выходных токенов. Для структурированного рациона предел зависит от числа
вариантов и приёмов пищи и составляет до 4 200 токенов. Повторы SDK отключены.
Запрос имеет общий дедлайн 20 с по умолчанию.
Ошибки провайдера и таймаут возвращают 502 и 504 соответственно.

Для релиза с поддержкой весовых товаров обновляйте `api` и `catalogue`
вместе. Новая версия каталога для продажи по килограмму возвращает
`sold_by_weight: true`, которое прежний строгий валидатор API отклоняет.
Публичный HTTP-контракт корзины использует те же поля и граммовки.

Проверка с хоста для публичного режима.

```sh
curl -fsS http://127.0.0.1:18083/api/health
curl -fsS -H 'Host: flottiee-server.tail5d1467.ts.net' http://127.0.0.1:18083/ >/dev/null
```

Порт хоста по умолчанию — `127.0.0.1:18083`. Он выбран отдельно от порта
`18082` существующего тестового запуска. Для локального доступа с другого
компьютера можно пробросить этот порт через SSH. Действующий HTTPS-маршрут
обслуживает фронтенд и API на одном origin.

## Доступ и лимиты

- Направляйте /auth/* и /api/* на API без изменения пути и query.
  Передавайте исходный Host (с нестандартным портом), Authorization, Origin,
  Cookie, X-CSRF-Token и все отдельные Set-Cookie. Отклоняйте неизвестные
  хосты, перенаправляйте HTTP на HTTPS до приложения, включите HSTS.
  Отключите кэширование и запись query, заголовков, тел и ответов в логи,
  включая CDN, трассировку и ошибки прокси. Особенно важен /auth/callback.
  Не доверяйте входящим от клиента Forwarded и X-Forwarded-*.
- В публичном режиме открыты оболочка и assets интерфейса, health,
  GET /auth/login, GET /auth/callback и CORS preflight с разрешённых
  origin. Swagger, ReDoc и OpenAPI по HTTPS в публичном режиме выключены.
  Чат, диалоги, память, действия, PDF, /auth/me и /auth/logout требуют
  сессию Яндекс ID. В закрытом режиме Basic действует дополнительно,
  включая frontend и OAuth. Health и CORS preflight остаются доступными.
- API_REQUESTS_PER_MINUTE от 1 до 10000, по умолчанию 60 на аккаунт для
  /api/*, кроме health. Вход, callback, анонимные запросы и ошибки Basic
  имеют отдельные лимиты по IP, /auth/me и /auth/logout по аккаунту.
  Счётчики в памяти процесса. За прокси клиенты могут разделять IP-лимит.
- LIVE_CHAT_REQUESTS_PER_DAY от 1 до 100000, по умолчанию 200 на весь
  сервис в режимах с LLM. Оба маршрута чата расходуют общий лимит после
  проверки доступа и проверки, что агент свободен. В лимит входят
  принятые запросы, даже если они завершились ошибкой или обошлись без
  провайдера. Счётчик хранится в SQLite, новый период начинается в 00:00
  UTC. При 429 учитывайте Retry-After. Один чат может сделать до двух
  вызовов провайдера без повторов SDK, поэтому лимит запросов задаёт
  верхнюю границу вызовов приложения, а стоимость зависит от токенов.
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
| `user_data` | `/var/lib/nutri` | Диалоги, пары реплик с источниками, аккаунты, сессии, профиль, действия и дневной счётчик live-чата |
| `rag_index` | `/app/rag/data/cache` | Кэш эмбеддингов. Исходный корпус лежит в образе, кэш перестраивается при изменении чанков |

Данные сохраняются при пересоздании контейнера с тем же Compose-проектом.
Для штатных обновлений сохраняйте volumes. Диалоги из ранее запущенного
варианта с хранением в оперативной памяти автоматически не переносятся.

Для действующего сервера используйте [команды обновления](#обновление-действующего-сервера).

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
  Прерванные действия каталога переходят из processing в unknown без повтора.

`MCP_URL` задаёт адрес каталога. Если переменная отсутствует, Compose
подставляет `http://catalogue:8123/mcp`. Пустое значение отключает вызовы
каталога. База каталога находится в именованном томе `catalogue_data`.
Контейнеру нужен исходящий HTTPS к `mcp.vkusvill.ru`. Порт каталога доступен
внутри проекта. `MCP_TIMEOUT_SECONDS` по умолчанию 40.
`AGENT_MAX_STEPS` — 1 или 2. [Контракт и проверка протокола](INTEGRATIONS.md).

Для контейнерной проверки используйте из корня проекта
`.venv/bin/python backend/tests/docker_smoke.py`. Нужны запущенный Docker
и Compose. Скрипт собирает образ, использует одноразовый проект и временные
секреты, затем проверяет `health`, PDF, офлайн-ответ и сохранность сессии,
истории и памяти после перезапуска и пересоздания контейнера. Затем
скрипт включает Basic и проверяет оба уровня входа. Тестовая сессия создаётся
в одноразовой БД. Обычный прогон проверяет недоступный апстрим, включая
отказ подготовить корзину и статус `unknown` после подтверждения
синтетического предложения. Флаг `NUTRI_VERIFY_VKUSVILL=1` добавляет живой сценарий
поиска, карточки, КБЖУ, подтверждения корзины из двух товаров, повторного
запроса после пересоздания контейнера и недоступности ВкусВилла. LLM остаётся
в офлайн-режиме. Для проверки реального OAuth используйте сценарий ниже.

## Обновление действующего сервера

Действующий публичный адрес — `https://flottiee-server.tail5d1467.ts.net`.
Инструкция использует существующий Compose-проект `nutri-agent-stage2`,
каталог `/srv/storage/services/nutri-agent-stage2` и upstream
`127.0.0.1:18083`. Команды проверяют тома и адрес публикации перед
переключением. Развёртывание использует уже зарегистрированный callback
и существующий HTTPS-маршрут.

### Передача релиза

Из локального репозитория поместите проверенные изменения в релизный коммит.
Следующие команды берут именно этот коммит из `HEAD`. Если изменения ещё в
рабочем дереве, архив их не включит.

```bash
(
  set -euo pipefail
  test -z "$(git status --porcelain --untracked-files=normal)"
  REV=$(git rev-parse --verify HEAD)
  HOST=flottiee@100.68.53.53
  ROOT=/srv/storage/services/nutri-agent-stage2
  git archive --format=tar HEAD | ssh "$HOST" \
    "set -eu; umask 022; mkdir '$ROOT/releases/$REV'; tar -xf - -C '$ROOT/releases/$REV'"
  printf 'REV=%s\n' "$REV"
)
```

### Резервная копия, сборка и переключение

На сервере откройте Bash, задайте `REV` из вывода выше и выполните блок
в этой же сессии. Корневые `.env` и `.secrets` используются на месте.
Отдельный release-файл фиксирует публичный режим и текущий origin.

```bash
set -euo pipefail
ROOT=/srv/storage/services/nutri-agent-stage2
PROJECT=nutri-agent-stage2
ORIGIN=https://flottiee-server.tail5d1467.ts.net
REV=ВСТАВЬТЕ_ХЕШ_ИЗ_ПРЕДЫДУЩЕГО_ШАГА
[[ "$REV" =~ ^[0-9a-f]{40}$ ]]
ACTIVE=$(docker ps --filter "label=com.docker.compose.project=$PROJECT" \
  --filter "label=com.docker.compose.service=api" --format '{{.ID}}')
[[ "$ACTIVE" =~ ^[0-9a-f]{12}$ ]]
test "$(docker port "$ACTIVE" 8000/tcp)" = '127.0.0.1:18083'
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/nutri"}}{{.Name}}{{end}}{{end}}' "$ACTIVE")" = "$PROJECT"_user_data
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app/rag/data/cache"}}{{.Name}}{{end}}{{end}}' "$ACTIVE")" = "$PROJECT"_rag_index
test -f "$ROOT/.env"
test -d "$ROOT/.secrets"

# Сохраните путь к Compose-файлам прежнего релиза для отката.
PREVIOUS_DIR=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$ACTIVE")
IFS=, read -r -a PREVIOUS_FILES <<< "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$ACTIVE")"
rollback=(docker compose --project-directory "$PREVIOUS_DIR" --env-file "$ROOT/.env" -p "$PROJECT")
for file in "${PREVIOUS_FILES[@]}"; do
  test -f "$file"
  rollback+=(-f "$file")
done
printf 'Rollback: '
printf '%q ' "${rollback[@]}" up -d --no-build --wait --wait-timeout 120 api
printf '\n'

cd "$ROOT/releases/$REV"
ln -s ../../.secrets .secrets
cat > compose.release.yaml <<EOF
services:
  api:
    image: $PROJECT:$REV
    environment:
      REQUIRE_API_AUTH: "false"
      PUBLIC_ORIGIN: "$ORIGIN"
      FRONTEND_URL: "$ORIGIN"
      YANDEX_REDIRECT_URI: "$ORIGIN/auth/callback"
      CORS_ORIGINS: ""
EOF
export NUTRI_BIND_HOST=127.0.0.1 NUTRI_PORT=18083
compose() {
  docker compose --env-file "$ROOT/.env" -p "$PROJECT" \
    -f compose.yaml -f compose.release.yaml "$@"
}
compose config -q
compose build api

(
  umask 077
  mkdir -p "$ROOT/backups"
  PARTIAL=$(mktemp --suffix=.partial "$ROOT/backups/pre-public-$REV.XXXXXXXX")
  docker exec -i "$ACTIVE" python - > "$PARTIAL" <<'PY'
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

source = Path(os.environ["DATABASE_PATH"]).as_uri() + "?mode=ro"
with TemporaryDirectory() as work:
    target = Path(work) / "backup.sqlite3"
    with closing(sqlite3.connect(source, uri=True)) as live:
        with closing(sqlite3.connect(target)) as backup:
            live.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise SystemExit("SQLite backup integrity check failed")
    with target.open("rb") as copy:
        shutil.copyfileobj(copy, sys.stdout.buffer)
PY
  test -s "$PARTIAL"
  BACKUP=${PARTIAL%.partial}.sqlite3
  mv "$PARTIAL" "$BACKUP"
  printf 'SQLite backup: %s\n' "$BACKUP"
)

compose up -d --no-build --wait --wait-timeout 120 api
compose ps
curl -fsS http://127.0.0.1:18083/api/health
```

### Проверка через HTTPS и откат

```bash
set -euo pipefail
ORIGIN=https://flottiee-server.tail5d1467.ts.net
test "$(curl -sS -o /dev/null -w '%{http_code}' "$ORIGIN/")" = 200
test "$(curl -sS -o /dev/null -w '%{http_code}' "$ORIGIN/api/health")" = 200
test "$(curl -sS -o /dev/null -w '%{http_code}' "$ORIGIN/auth/login")" = 303
test "$(curl -sS -o /dev/null -w '%{http_code}' "$ORIGIN/auth/me")" = 401
test "$(curl -sS -o /dev/null -w '%{http_code}' "$ORIGIN/api/dialogs")" = 401
test "$(curl -sS -o /dev/null -w '%{http_code}' \
  -H 'Content-Type: application/json' --data '{"message":"Составь рацион на день"}' \
  "$ORIGIN/api/chat")" = 401
if curl -sS -D - -o /dev/null "$ORIGIN/auth/me" | grep -qi '^www-authenticate:'; then
  echo 'Обнаружен неожиданный HTTP Basic challenge' >&2
  exit 1
fi
```

Выполните ручной сценарий с двумя тестовыми аккаунтами ниже и сверку
старого диалога в прежнем аккаунте. Проверьте фильтрацию query callback
в журналах существующего HTTPS-маршрута и отсутствие кэширования API.
При откате выполните команду `Rollback` из вывода перед сборкой. Если
массив `rollback` ещё в текущем Bash, выполните
`"${rollback[@]}" up -d --no-build --wait --wait-timeout 120 api`.
Предыдущая версия продолжит использовать текущий том. Новый релиз
добавляет только отдельную таблицу дневного счётчика. Резервную копию
храните с правами 0600. Обычный откат образа не требует возврата базы к
прошлому состоянию.

## Проверка LLM после публикации

Для релиза оркестратора используйте существующую процедуру обновления API
с резервной копией и пересборкой образа, которая включает сборку frontend.
Схема SQLite для этого релиза сохраняется. Сохраните действующие секреты
и параметры окружения. Для совместных сценариев нужен `AGENT_MAX_STEPS=2`.

После входа в режиме live проверьте [демонстрационные запросы](../docs/architecture.md#три-запроса-для-демонстрации)
в обоих чатах. В успешной совместной консультации должны появиться два
раздела, источники и метки двух агентов. Сверьте `agent_route`,
`agent_started`, `agent_handoff` и `llm_usage` для одного `request_id`.
Откройте PDF и проверьте, что при ответе на одиночный вопрос вызван один
специалист.
При отключённом MCP запрос «Найди продукт овёс» должен сообщить, что
каталог недоступен. Контракт работы из браузера см. в [API.md](API.md).

## Ручная проверка с настоящим Яндекс ID

1. Проверьте зарегистрированный адрес, TLS и фильтрацию логов. Откройте
   /auth/me в чистом профиле. Ожидается 401 без заголовка WWW-Authenticate.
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
