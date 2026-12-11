import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from rag.agent import OpenAIChatClient, build_agent

from .chat import CHAT_ERRORS, run_chat
from .config import load_settings
from .dialogs import router as dialogs_router
from .schemas import ChatRequest, ChatResponse, HealthResponse


def create_app() -> FastAPI:
    settings = load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        llm = None
        if settings.openai_api_key is not None:
            llm = OpenAIChatClient(
                model=settings.openai_model,
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=settings.openai_base_url,
            )
            llm.client = llm.client.with_options(
                timeout=settings.chat_timeout, max_retries=0
            )
        app.state.chat_task = None
        app.state.chat_timeout = settings.chat_timeout
        app.state.dialogs = {}
        try:
            app.state.agent = await asyncio.to_thread(
                build_agent, embedding=settings.embedding_model, llm=llm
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
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "PUT"],
        allow_headers=["Content-Type"],
    )

    @app.get("/api/health", tags=["Сервис"])
    async def health() -> HealthResponse:
        return HealthResponse()

    @app.post("/api/chat", tags=["Чат без истории"], responses=CHAT_ERRORS)
    async def chat(body: ChatRequest, request: Request) -> ChatResponse:
        return await run_chat(request, body.message)

    app.include_router(dialogs_router)
    return app


app = create_app()
