"""Запуск каталога: python -m catalogue из каталога yl13-nutri-agent."""
import logging
import os

import uvicorn

from .server import create_app


def main():
    # Транспорт SDK пишет сырые JSON-RPC ответы.
    for namespace in ("mcp", "httpcore", "httpx"):
        logging.getLogger(namespace).setLevel(logging.WARNING)
    uvicorn.run(
        create_app(),
        host=os.getenv("CATALOGUE_HOST", "127.0.0.1"),
        port=int(os.getenv("CATALOGUE_PORT", "8123")),
        log_level="info",
    )


if __name__ == "__main__":
    main()
