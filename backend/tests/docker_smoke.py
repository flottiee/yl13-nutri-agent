"""Run from repo root. Uses an isolated Compose project and disposable volumes."""
import os
import re
import secrets
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx


def main():
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "openai_api_key").touch()
        (work / "yandex_client_secret").write_text(secrets.token_hex(24))
        for name in ("openai_api_key", "yandex_client_secret"):
            (work / name).chmod(0o444)
        config = work / "compose.yaml"
        config.write_text((root / "compose.yaml").read_text()
                          .replace("build: .", f'build: "{root}"')
                          .replace("file: ./.secrets/", "file: ./"))
        cmd = ["docker", "compose", "-p", "nutri-check-" + uuid4().hex[:12], "-f", str(config)]
        env = dict(os.environ, NUTRI_PORT="0", NUTRI_BIND_HOST="127.0.0.1", API_USERNAME="test",
                   REQUIRE_API_AUTH="false",
                   PUBLIC_ORIGIN="https://nutri.invalid", FRONTEND_URL="", CORS_ORIGINS="",
                   YANDEX_CLIENT_ID="fixture", YANDEX_REDIRECT_URI="", SESSION_TTL_SECONDS="600",
                   MCP_URL="", LLM_MODE="offline", OPENAI_BASE_URL="",
                   AGENT_MAX_STEPS="2", API_REQUESTS_PER_MINUTE="60")
        def compose(*args, basic=False):
            files = ["-f", str(work / "compose.basic.yaml")] if basic else []
            return subprocess.check_output(cmd + files + list(args), text=True, env=env)

        def base():
            return "http://" + compose("port", "api", "8000").strip()

        try:
            compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
            with httpx.Client(timeout=30) as client:
                api = base()
                client.headers["Host"] = "nutri.invalid"
                assert client.get(api + "/api/health").is_success
                denied = client.get(api + "/api/dialogs")
                assert denied.status_code == 401 and "WWW-Authenticate" not in denied.headers
                assert client.post(api + "/api/chat", json={"message": "Составь рацион"}).status_code == 401
                page = client.get(api + "/")
                page.raise_for_status()
                asset = re.search(r'src="(/assets/[^"]+\.js)"', page.text)[1]
                assert "javascript" in client.get(api + asset).headers["content-type"]
                assert client.get(api + "/auth/login").status_code == 303
                # Seed only the disposable DB. Exercise real middleware over loopback HTTP
                # with an explicit Cookie header since production cookies require TLS.
                sid = compose("exec", "-T", "api", "python", "-c",
                              "import os,sqlite3; from backend.session import rotate; "
                              "db=sqlite3.connect(os.environ['DATABASE_PATH']); "
                              "print(rotate(db,'101','',600))").strip()
                client.headers["Cookie"] = "__Host-nutri=" + sid
                account = client.get(api + "/auth/me").json()
                client.headers["X-CSRF-Token"] = account["csrf_token"]
                path = "/api/dialogs/" + client.post(api + "/api/dialogs").json()["id"]
                def send(text):
                    res = client.post(api + path + "/messages", json={"message": text})
                    res.raise_for_status()
                    return res.json()["assistant_message"]
                reply = send("Составь рацион на день")
                assert "Офлайн" in reply["content"] and reply["sources"]
                pdf = client.get(api + reply["sources"][0]["url"], headers={"Range": "bytes=0-4"})
                assert pdf.content[:5] == b"%PDF-"
                joint = send("Составь план тренировок дома и рацион на день для здорового взрослого.")
                assert joint["allowed"] and joint["agents"] == ["trainer", "nutri"]
                assert joint["content"].count("Офлайн-подборка") == 2 and joint["sources"]
                send("Запомни: тренируюсь утром")
                action, = client.get(api + path + "/actions").json()
                assert client.put(api + path + f"/actions/{action['id']}/decision",
                                  json={"decision":"confirm"}).json()["status"] == "confirmed"
                for operation in (("restart", "api"),
                                  ("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "120")):
                    compose(*operation)
                    compose("up", "-d", "--no-recreate", "--wait", "--wait-timeout", "120")
                    api = base()
                    assert client.get(api + "/auth/me").json() == account
                    assert client.get(api + path).status_code == 200
                    history = client.get(api + path + "/messages").json()
                    assert len(history) == 6 and history[3] == joint
                    item, = client.get(api + path + "/memory").json()
                    assert item["content"] == "тренируюсь утром"
                    action, = client.get(api + path + "/actions").json()
                    assert action["status"] == "confirmed"
                assert client.post(api + "/auth/logout").status_code == 204
                assert client.get(api + "/auth/me").status_code == 401
                print("Public Compose: assets, single/joint offline chat, PDF, logout and SQLite persistence OK")
                password = secrets.token_hex(24)
                secret = work / "api_password"
                secret.write_text(password)
                secret.chmod(0o444)
                (work / "compose.basic.yaml").write_text(
                    (root / "compose.basic.yaml").read_text().replace("file: ./.secrets/", "file: ./")
                )
                compose("up", "-d", "--wait", "--wait-timeout", "120", basic=True)
                api = base()
                client.headers.pop("Cookie")
                denied = client.get(api + "/")
                assert denied.status_code == 401 and denied.headers["WWW-Authenticate"].startswith("Basic ")
                assert client.get(api + "/", auth=("test", password)).status_code == 200
                assert client.get(api + "/auth/me", auth=("test", password)).status_code == 401
                print("Basic Compose: gate enabled and personal session still required")
        finally:
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()
