# Backend

FastAPI загружает общий RAG-индекс для тренера и нутрициолога при старте.
Без ключа модель не вызывается, и агент собирает ответ из фрагментов базы знаний.
При наличии ключа используется существующий `OpenAIChatClient` из `rag/agent.py`.

## Запуск

Для домашнего сервера используйте [инструкцию Docker Compose](DEPLOY.md).

Из корня репозитория с Python 3.11 или новее.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
cp -n .env.example .env
.venv/bin/python -m uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000
```

Для LLM укажите `OPENAI_API_KEY` и при необходимости `OPENAI_MODEL` и
`OPENAI_BASE_URL` в локальном `.env`. Переменные окружения процесса имеют
приоритет над файлом. Для офлайн-режима оставьте ключ пустым и используйте
`RAG_EMBEDDING_MODEL=hashing`. Другие энкодеры требуют зависимостей модуля RAG.
`CHAT_TIMEOUT_SECONDS` задаёт дедлайн ответа и таймаут SDK.
`CORS_ORIGINS` принимает список origin через запятую.

## Подключение команды

- Frontend может использовать `http://127.0.0.1:8000` как базовый URL и пройти
  сценарии диалога, источников, памяти и подтверждений по [контракту HTTP](API.md).
- RAG/MCP-разработчик может опираться на [контракт Retriever и MCP](INTEGRATIONS.md).
- Swagger UI доступен по адресу `http://127.0.0.1:8000/docs`, схема OpenAPI —
  по `http://127.0.0.1:8000/openapi.json`. Legacy-маршрут `POST /api/chat`
  продолжает работать с прежними запросом и ответом.

Быстрая проверка после запуска.

```sh
curl -fsS http://127.0.0.1:8000/api/health
curl -fsS http://127.0.0.1:8000/api/dialogs \
  -H 'Content-Type: application/json' \
  --data '{"title":"Проверка интерфейса","demo":true}'
```

Запускайте один процесс Uvicorn. При запуске Python напрямую
диалоги по умолчанию хранятся в файле `nutri.sqlite3` рабочего каталога. Для хранения на диске
задайте `DATABASE_PATH` с путём в существующем каталоге. Compose уже
задаёт путь внутри постоянного volume и требует командный пароль.
Диалоги изолированы по cookie пользователя.

## Тесты

```sh
.venv/bin/python -m pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest backend/tests -q
```

Тесты покрывают HTTP, SQLite, настоящий MCP SDK и совместимый с OpenAI
транспорт с детерминированными ответами. Ключ для тестов не требуется.

Архитектура, матрица ТЗ, ограничения и ручной сценарий находятся в
[STATUS.md](STATUS.md). Контейнерную проверку можно воспроизвести командой
`.venv/bin/python backend/tests/docker_smoke.py`. Она использует отдельный
Compose-проект, временные secrets и удаляет свои тестовые volumes.
