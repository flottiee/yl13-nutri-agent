# Каталог ВкусВилл (MCP)

Адаптер над официальным MCP-сервером ВкусВилл (`https://mcp001.vkusvill.ru/mcp`),
выдающий контракту Nutri Agent. Корзина собирается реальная: `create_basket`
возвращает настоящую ссылку на корзину ВкусВилл. Заказ не оформляется:
`create_order` отдаёт только учебную квитанцию (`simulate=true`).

## Запуск

```sh
pip install -r requirements.txt
python -m catalogue            # http://127.0.0.1:8123/mcp
```

## Инструменты

`search_products`, `get_product`, `calculate_nutrition`, `create_order`,
`create_basket` (корзина на основе рациона, ссылка `basket_url`).

## Переменные

| Переменная | По умолчанию |
| --- | --- |
| `CATALOGUE_HOST` / `CATALOGUE_PORT` | `127.0.0.1` / `8123` |
| `CATALOGUE_DB_PATH` | `catalogue.sqlite3` |
| `VKUSVILL_MCP_URL` | `https://mcp001.vkusvill.ru/mcp` |
| `VKUSVILL_TIMEOUT_SECONDS` | `8` |
| `VKUSVILL_CACHE_TTL_SECONDS` | `300` |

## Проверка

```sh
python -m pytest tests -q      # юнит-тесты (без сети)
python -m catalogue.verify     # полный контракт против живого ВкусВилл
```

Контракт — в `INTEGRATIONS.md` (раздел «Контракт каталога»).
