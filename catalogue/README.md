# Каталог ВкусВилл

Командный FastMCP-адаптер над публичным MCP ВкусВилла. Реализовал [naskaz28 в PR №3](https://github.com/flottiee/yl13-nutri-agent/pull/3).
Поддерживает поиск товаров, карточку, КБЖУ, учебную квитанцию и создание настоящей
ссылки на корзину. Покупку оформляет пользователь на сайте или в приложении магазина.

При запуске Compose бэкенд обращается к `catalogue:8123` внутри Docker-сети.
Прямой локальный запуск из корня проекта слушает только loopback.

```sh
python -m pip install -r catalogue/requirements.txt
python -m catalogue
```

| Переменная | По умолчанию при прямом запуске |
| --- | --- |
| `CATALOGUE_HOST` / `CATALOGUE_PORT` | `127.0.0.1` / `8123` |
| `CATALOGUE_DB_PATH` | `catalogue.sqlite3` |
| `VKUSVILL_MCP_URL` | `https://mcp.vkusvill.ru/mcp` |
| `VKUSVILL_TIMEOUT_SECONDS` | `12` |
| `CATALOGUE_BASKET_TIMEOUT_SECONDS` | `35` |
| `VKUSVILL_CACHE_TTL_SECONDS` | `300` |

```sh
python -m pip install -r backend/requirements-dev.txt
python -m pytest catalogue/tests -q
python -m catalogue.verify
```

Проверка `catalogue.verify` использует реальный ВкусВилл, создаёт тестовую ссылку
и не совершает покупку. Код возврата 1 означает провал проверки.

[HTTP-сценарий и контракт](../backend/INTEGRATIONS.md#контракт-каталога) ·
[Преобразование данных ВкусВилла](INTEGRATIONS.md)
