import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager, closing, suppress
from math import isfinite
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from rag.agent import OpenAIChatClient

from .access import Access
from .account_data import Store as AccountStore, router as account_data_router
from .agents import FACT, ORDER, PDF_DIR, build_agent
from .auth import router as auth_router
from .chat import CHAT_ERRORS, ProviderResponseError, chat_event, remaining_chat_time, run_chat
from .config import load_settings
from .dialogs import router as dialogs_router
from .llm_response import IncompleteResponseError, checked_message
from .personalization import load_personal_context
from .products import ProductClient
from .schemas import ChatRequest, ChatResponse, HealthResponse
from .storage import migrate


class BoundedChatClient(OpenAIChatClient):
    def complete(self, messages, **kwargs):
        remaining = remaining_chat_time()
        if isfinite(remaining):
            kwargs["timeout"] = remaining
        started = monotonic()
        chat_event("llm_started")
        try:
            return super().complete(messages, **kwargs)
        except IncompleteResponseError as error:
            reason = error.finish_reason
            chat_event("llm_incomplete", reason=reason if reason in (
                "length", "content_filter", "tool_calls", "function_call",
            ) else "other")
            raise ProviderResponseError() from None
        except (AttributeError, TypeError, ValueError):
            raise ProviderResponseError() from None
        finally:
            chat_event("llm_finished", duration_ms=round((monotonic() - started) * 1000))

    def report_usage(self, usage):
        chat_event("llm_usage", input_tokens=usage.prompt_tokens if usage else None,
                   output_tokens=usage.completion_tokens if usage else None)

    def response_text(self, response):
        content = checked_message(response).content
        if not isinstance(content, str) or not content.strip():
            raise ValueError("В ответе нет текста")
        return content


def create_app() -> FastAPI:
    settings = load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Third-party transports can log raw JSON-RPC responses and session tokens.
        for namespace in ("mcp", "httpcore", "httpx", "openai"):
            logging.getLogger(namespace).setLevel(logging.CRITICAL + 1)
        logging.getLogger("uvicorn.access").disabled = True
        llm = None
        if settings.use_llm:
            endpoint = settings.openai_base_url or "https://api.openai.com/v1"
            headers = None
            if urlsplit(endpoint).hostname == "ai.api.cloud.yandex.net":
                headers = {"x-data-logging-enabled": "false"}
            llm = BoundedChatClient(
                model=settings.openai_model,
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=endpoint,
                project=settings.openai_project,
                default_headers=headers,
            )
            llm.client = llm.client.with_options(
                timeout=settings.chat_timeout, max_retries=0
            )
            logging.getLogger("uvicorn.error.llm").info("LLM enabled model=%s", settings.openai_model)
        else:
            logging.getLogger("uvicorn.error.llm").info("LLM offline mode")
        app.state.chat_task = None
        app.state.chat_timeout = settings.chat_timeout
        try:
            with closing(sqlite3.connect(settings.database_path)) as connection:
                migrate(connection)
                app.state.db = connection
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

    public_https = settings.secure and not settings.require_api_auth
    app = FastAPI(
        title="AI-нутрициолог + тренер",
        lifespan=lifespan,
        redirect_slashes=False,
        openapi_url=None if public_https else "/openapi.json",
        docs_url=None if settings.secure else "/docs",
        redoc_url=None if settings.secure else "/redoc",
    )
    app.state.settings = settings
    app.include_router(auth_router)
    app.add_middleware(Access, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "PUT"],
        allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
        expose_headers=["Retry-After"],
    )

    @app.get("/api/health", tags=["Сервис"])
    async def health() -> HealthResponse:
        return HealthResponse()

    @app.post("/api/chat", tags=["Чат без истории"], responses=CHAT_ERRORS)
    async def chat(body: ChatRequest, request: Request, store: AccountStore) -> ChatResponse:
        personal, _ = load_personal_context(store, body.message)
        context = {"personal": personal} if personal.profile or personal.journal else {}
        result = await run_chat(request, body.message, **context)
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
    app.include_router(account_data_router)
    web = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if (web / "index.html").is_file():
        @app.get("/", include_in_schema=False)
        async def frontend_index():
            return FileResponse(web / "index.html")

        @app.get("/favicon.svg", include_in_schema=False)
        async def frontend_favicon():
            return FileResponse(web / "favicon.svg")

        app.mount("/assets", StaticFiles(directory=web / "assets"), name="frontend-assets")
    return app


app = create_app()
