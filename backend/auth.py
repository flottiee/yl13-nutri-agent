import asyncio
import re
from base64 import urlsafe_b64encode
from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from . import session
from .config import Settings

router = APIRouter(prefix="/auth", tags=["Яндекс ID"])


def configured(request: Request) -> Settings:
    settings = request.app.state.settings
    if not settings.client_id or not settings.client_secret:
        raise HTTPException(503, "Вход через Яндекс ID не настроен")
    return settings


@router.get("/login", status_code=303)
async def login(request: Request):
    settings = configured(request)
    state, verifier = token_urlsafe(32), token_urlsafe(32)
    session.begin(request.app.state.db, state, verifier)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.client_id,
            "redirect_uri": settings.redirect_uri,
            "scope": "login:info",
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"="),
        }
    )
    response = RedirectResponse("https://oauth.yandex.ru/authorize?" + query, 303)
    response.set_cookie(
        settings.cookie + "_pkce",
        verifier,
        max_age=session.STATE_TTL,
        secure=settings.secure,
        httponly=True,
        samesite="lax",
    )
    return response


def provider_client():
    return httpx.AsyncClient(timeout=5, trust_env=False)


async def identity(settings: Settings, code: str, verifier: str) -> str:
    async with asyncio.timeout(12), provider_client() as client:
        response = await client.post(
            "https://oauth.yandex.ru/token",
            auth=(settings.client_id, settings.client_secret.get_secret_value()),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": settings.redirect_uri,
            },
        )
        if response.status_code == 400:
            raise HTTPException(400, "Код авторизации не принят")
        data = response.raise_for_status().json()
        if not isinstance(data, dict) or data.get("token_type") not in ("bearer", "Bearer"):
            raise ValueError
        token = data.get("access_token")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,4096}", token):
            raise ValueError
        response = await client.get(
            "https://login.yandex.ru/info?format=json", headers={"Authorization": "OAuth " + token}
        )
        profile = response.raise_for_status().json()
        if not isinstance(profile, dict) or profile.get("client_id") != settings.client_id:
            raise ValueError
        uid = profile.get("id")
        if not isinstance(uid, str) or not re.fullmatch(r"[0-9]{1,64}", uid):
            raise ValueError
        return uid


@router.get("/callback", status_code=303)
async def callback(request: Request):
    settings = configured(request)
    db = request.app.state.db
    params = request.query_params
    verifier = request.cookies.get(settings.cookie + "_pkce", "")
    state = params.get("state", "")
    if (
        len(params.getlist("state")) != 1
        or not re.fullmatch(r"[\w-]{43}", state, re.ASCII)
        or not re.fullmatch(r"[\w-]{43}", verifier, re.ASCII)
    ):
        raise HTTPException(400, "Неверный запрос входа")
    code = params.get("code", "")
    if (
        "error" in params
        or len(params.getlist("code")) != 1
        or not re.fullmatch(r"[!-~]{1,1024}", code)
    ):
        code = ""
    if not session.consume(db, state, verifier, code, settings.client_secret.get_secret_value()):
        raise HTTPException(400, "Начните вход заново")
    if "error" in params:
        return RedirectResponse(settings.frontend_url + "/?login_error=denied", 303)
    if not code:
        raise HTTPException(400, "Некорректный код авторизации")
    previous = request.cookies.get(settings.cookie, "")
    if previous and not session.resolve(db, previous):
        previous = ""
    try:
        uid = await identity(settings, code, verifier)
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Яндекс ID не ответил вовремя") from None
    except (httpx.HTTPError, ValueError, RecursionError):
        raise HTTPException(502, "Не удалось проверить Яндекс ID") from None
    sid = session.rotate(db, uid, previous, settings.session_ttl)
    if sid is None:
        raise HTTPException(409, "Сессия изменилась, начните вход заново")
    response = RedirectResponse(settings.frontend_url + "/", 303)
    response.delete_cookie(settings.cookie + "_pkce", secure=settings.secure, httponly=True)
    response.set_cookie(
        settings.cookie,
        sid,
        max_age=settings.session_ttl,
        secure=settings.secure,
        httponly=True,
        samesite="lax",
    )
    return response


class Account(BaseModel):
    user_id: str
    csrf_token: str


@router.get("/me")
async def me(request: Request) -> Account:
    return Account(user_id=request.state.user_id, csrf_token=request.state.csrf_token)


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    settings = request.app.state.settings
    cookie = settings.cookie
    session.revoke(
        request.app.state.db, request.cookies[cookie], request.cookies.get(cookie + "_pkce", "")
    )
    response = Response(status_code=204)
    for name in (cookie, cookie + "_pkce"):
        response.delete_cookie(name, secure=settings.secure, httponly=True)
    return response
