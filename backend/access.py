from base64 import b64encode
from collections import deque
from math import ceil
from secrets import compare_digest
from time import monotonic

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse


class TestAPIAccess:
    def __init__(
        self, app, username: str, password: str | None, requests_per_minute: int,
        allowed_origins: list[str],
    ):
        self.app = app
        self.basic_token = (
            b64encode(f"{username}:{password}".encode()) if password is not None else None
        )
        self.requests_per_minute = requests_per_minute
        self.allowed_origins = set(allowed_origins)
        self.request_times: deque[float] = deque()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (
            scope["path"] == "/api/health" and scope["method"] in {"GET", "HEAD"}
        ):
            await self.app(scope, receive, send)
            return

        async def send_private(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if self.basic_token is not None:
            authorization = dict(scope["headers"]).get(b"authorization", b"")
            scheme, _, supplied_token = authorization.partition(b" ")
            if scheme.lower() != b"basic" or not compare_digest(supplied_token, self.basic_token):
                response = JSONResponse(
                    {"detail": "Требуется доступ команды"},
                    status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="Nutri Agent", charset="UTF-8"'},
                )
                await response(scope, receive, send_private)
                return

            origin = Headers(scope=scope).get("origin")
            if (
                scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}
                and origin is not None
                and origin not in self.allowed_origins
            ):
                response = JSONResponse(
                    {"detail": "Источник запроса не разрешён"}, status_code=403
                )
                await response(scope, receive, send_private)
                return

        if self.requests_per_minute and scope["path"].startswith("/api/"):
            now = monotonic()
            while self.request_times and self.request_times[0] <= now - 60:
                self.request_times.popleft()
            if len(self.request_times) >= self.requests_per_minute:
                retry_after = ceil(self.request_times[0] + 60 - now)
                response = JSONResponse(
                    {"detail": "Лимит запросов исчерпан"},
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
                await response(scope, receive, send_private)
                return
            self.request_times.append(now)

        await self.app(scope, receive, send_private)
