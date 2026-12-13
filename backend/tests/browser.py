from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient


def start(client, **kwargs):
    response = client.get("/auth/login", follow_redirects=False, **kwargs)
    assert response.status_code == 303
    return parse_qs(urlsplit(response.headers["location"]).query)


def sign_in(client, uid="101", **kwargs):
    state = start(client, **kwargs)["state"][0]
    result = client.get(
        "/auth/callback",
        params={"state": state, "code": uid + "-" + uuid4().hex},
        follow_redirects=False,
        **kwargs,
    )
    assert result.status_code == 303
    return load_account(client, **kwargs)


def load_account(client, **kwargs):
    account = client.get("/auth/me", **kwargs).json()
    client.headers["X-CSRF-Token"] = account["csrf_token"]
    return account["user_id"]


@contextmanager
def signed_client(app, cookies=None):
    with TestClient(app, base_url=app.state.settings.public_origin, cookies=cookies) as client:
        if cookies:
            load_account(client)
        else:
            sign_in(client)
        yield client
