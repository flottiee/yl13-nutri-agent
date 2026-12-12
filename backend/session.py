from hashlib import sha256
import re
from secrets import token_urlsafe
from typing import Annotated

from fastapi import Cookie, Request, Response


async def session_owner(request: Request, response: Response,
                        nutri_session: Annotated[str | None, Cookie()] = None) -> str:
    if not nutri_session or not re.fullmatch(r"[A-Za-z0-9_-]{43}", nutri_session):
        nutri_session = token_urlsafe(32)
        response.set_cookie("nutri_session", nutri_session, httponly=True,
                            secure=request.url.scheme == "https", samesite="lax",
                            path="/api", max_age=31536000)
    return sha256(nutri_session.encode()).hexdigest()
