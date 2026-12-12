import asyncio
import sqlite3
import logging
from contextlib import asynccontextmanager, closing, suppress

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from rag.agent import OpenAIChatClient
from .llm_response import checked_message

from .agents import FACT, ORDER, PDF_DIR, build_agent
from .products import ProductClient
from .access import TestAPIAccess
from .chat import CHAT_ERRORS, ProviderResponseError, run_chat
from .config import load_settings
from .dialogs import router as dialogs_router
from .schemas import ChatRequest, ChatResponse, HealthResponse
from .storage import DialogStore


class BoundedChatClient(OpenAIChatClient):
    def response_text(self, response):
        try:
            return checked_message(response).content
        except ValueError:
            raise ProviderResponseError() from None


def create_app() -> FastAPI:
    settings = load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Third-party transports can log raw JSON-RPC responses and session tokens.
        for namespace in ("mcp", "httpcore", "httpx", "openai"):
            logging.getLogger(namespace).setLevel(logging.CRITICAL + 1)
        logging.getLogger("uvicorn.access").disabled = True
        llm = None
        if settings.openai_api_key is not None:
            llm = BoundedChatClient(
                model=settings.openai_model,
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=settings.openai_base_url,
            )
            llm.client = llm.client.with_options(
                timeout=settings.chat_timeout, max_retries=0
            )
        app.state.chat_task = None
        app.state.chat_timeout = settings.chat_timeout
        try:
            with closing(sqlite3.connect(settings.database_path)) as connection:
                app.state.store = DialogStore(connection)
                app.state.products = ProductClient(settings.mcp_url, settings.mcp_timeout)
                app.state.agent = await asyncio.to_thread(
                    build_agent, embedding=settings.embedding_model, llm=llm,
                    products=app.state.products, max_steps=settings.max_steps
                )
                yield
        finally:
            if app.state.chat_task is not None:
                # The HTTP request may have ended while its worker was still running.
                with suppress(Exception):
                    await app.state.chat_task
            if llm is not None:
                llm.client.close()

    app = FastAPI(title="AI-нутрициолог + тренер", lifespan=lifespan)
    app.add_middleware(
        TestAPIAccess,
        username=settings.api_username,
        password=settings.api_password.get_secret_value() if settings.api_password else None,
        requests_per_minute=settings.api_requests_per_minute,
        allowed_origins=settings.cors_origins,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "PUT"],
        allow_headers=["Content-Type", "Authorization"],
        expose_headers=["Retry-After"],
    )

    @app.get("/api/health", tags=["Сервис"])
    async def health() -> HealthResponse:
        return HealthResponse()

    @app.post("/api/chat", tags=["Чат без истории"], responses=CHAT_ERRORS)
    async def chat(body: ChatRequest, request: Request) -> ChatResponse:
        result = await run_chat(request, body.message)
        if result.allowed and (FACT.fullmatch(body.message) or ORDER.fullmatch(body.message)):
            result.answer = "Создайте диалог через /api/dialogs и отправьте сообщение в него для подтверждения."
        return result

    @app.head("/api/sources/{filename}", include_in_schema=False)
    @app.get("/api/sources/{filename}", tags=["Источники"], response_class=FileResponse,
             responses={200: {"content": {"application/pdf": {}}}, 404: {"description": "PDF не найден"}})
    async def source_pdf(filename: str):
        path = PDF_DIR / filename
        if Path(filename).name != filename or path.suffix != ".pdf" or not path.is_file():
            raise HTTPException(404, "PDF не найден")
        return FileResponse(path, media_type="application/pdf")

    app.include_router(dialogs_router)
    return app


app = create_app()
