from base64 import b64encode
from collections import OrderedDict, deque
from math import ceil
from secrets import compare_digest
from time import monotonic
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import session
from .config import Settings


class Access:
    """Fail closed for all application routes, including legacy chat and PDF files."""

    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings
        self.basic_token = None
        if settings.api_password:
            password = settings.api_password.get_secret_value()
            self.basic_token = b64encode(f"{settings.api_username}:{password}".encode())
        self.windows = OrderedDict()

    def limited(self, group, key=None):
        bucket = (group, key)
        if bucket not in self.windows and len(self.windows) >= 4096:
            self.windows.popitem(last=False)
        window = self.windows.setdefault(bucket, deque())
        self.windows.move_to_end(bucket)
        now = monotonic()
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= self.settings.api_requests_per_minute:
            return JSONResponse(
                {"detail": "Лимит запросов исчерпан"},
                429,
                {"Retry-After": str(ceil(window[0] + 60 - now))},
            )
        window.append(now)
        return None

    def check(self, request):
        settings = self.settings
        if request.headers.getlist("host") != [urlsplit(settings.public_origin).netloc]:
            return JSONResponse({"detail": "Недопустимый хост"}, 400)
        peer = request.client.host if request.client else None
        if self.basic_token is not None:
            auth = dict(request.scope["headers"]).get(b"authorization", b"")
            scheme, _, supplied = auth.partition(b" ")
            if scheme.lower() != b"basic" or not compare_digest(supplied, self.basic_token):
                return self.limited("basic", peer) or JSONResponse(
                    {"detail": "Требуется доступ команды"},
                    401,
                    {"WWW-Authenticate": 'Basic realm="Nutri Agent", charset="UTF-8"'},
                )
        path = request.scope["path"]
        if path in {"/auth/login", "/auth/callback"} and request.method == "GET":
            return self.limited(path, peer)
        if request.method in {"GET", "HEAD"} and (
            path in {"/", "/favicon.svg"} or path.startswith("/assets/")
        ):
            return None
        if path in {"/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"}:
            return None

        sid = request.cookies.get(settings.cookie, "")
        user_id = session.resolve(request.app.state.db, sid) if sid else None
        if not user_id:
            return self.limited("anonymous", peer) or JSONResponse(
                {"detail": "Войдите через Яндекс ID"}, 401
            )
        request.state.user_id = user_id
        request.state.csrf_token = session.csrf_token(sid)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origins = request.headers.getlist("origin")
            csrf = request.headers.getlist("x-csrf-token")
            if (
                (origins and (len(origins) != 1 or origins[0] not in settings.cors_origins))
                or len(csrf) != 1
                or not compare_digest(csrf[0].encode(), request.state.csrf_token.encode())
            ):
                return JSONResponse({"detail": "Запрос отклонён"}, 403)
        if path.startswith("/api/"):
            return self.limited("api")
        return self.limited("logout" if path == "/auth/logout" else "account", user_id)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (
            scope["path"] == "/api/health" and scope["method"] in {"GET", "HEAD"}
        ):
            await self.app(scope, receive, send)
            return

        async def send_private(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Referrer-Policy"] = "no-referrer"
            await send(message)

        response = self.check(Request(scope))
        await (response or self.app)(scope, receive, send_private)
