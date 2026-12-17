"""Run from repo root. Uses an isolated Compose project and disposable volumes."""
import json
import os
import re
import secrets
import subprocess
import tempfile
from pathlib import Path
from time import monotonic
from uuid import uuid4

import httpx


def verify_live_catalogue(compose, env, client, api):
    dialog = client.post(api + "/api/dialogs", json={"persona": "nutri"}).raise_for_status().json()
    path = api + "/api/dialogs/" + dialog["id"]

    def send(text):
        response = client.post(path + "/messages", json={"message": text})
        return response.raise_for_status().json()

    def decide(action_id, decision):
        return client.put(path + f"/actions/{action_id}/decision", json={"decision": decision})

    started = monotonic()
    search = send("Найди продукт овсяные хлопья")["assistant_message"]
    assert search["allowed"] and "(64315)" in search["content"]
    card = send("Продукт 64315")["assistant_message"]
    assert card["allowed"] and "64315" in card["content"]
    nutrition = send("КБЖУ 64315 100 г")["assistant_message"]
    assert nutrition["allowed"] and "ккал" in nutrition["content"]
    text = "Корзина: овсяные хлопья 800 г; творог 5 400 г 400 г"
    first = send(text)["pending_action_id"]
    assert decide(first, "reject").json()["status"] == "rejected"
    assert decide(first, "confirm").status_code == 409
    action_id = send(text)["pending_action_id"]
    preview = client.get(path + "/actions").json()[-1]
    assert preview["id"] == action_id and preview["status"] == "pending" and "basket_url" not in preview
    items = [{k: item[k] for k in ("product_id", "grams")} for item in preview["basket_items"]]
    assert items == [{"product_id": "64315", "grams": 800}, {"product_id": "185", "grams": 400}]
    confirmed = decide(action_id, "confirm").raise_for_status().json()
    assert confirmed["status"] == "confirmed", confirmed["status"]
    assert re.fullmatch(r"https://vkusvill\.ru/mobile\?basket&share=[0-9]+", confirmed["basket_url"])
    assert decide(action_id, "confirm").json() == confirmed
    elapsed = monotonic() - started

    def replay():
        payload = json.dumps({"items": items, "action_id": action_id, "simulate": True})
        result = compose(
            "exec", "-T", "api", "python", "-c",
            "import asyncio,json,os,sys; from backend.products import ProductClient; "
            "from catalogue.models import BasketReceipt; "
            "client=ProductClient(os.environ['MCP_URL']); "
            "print(asyncio.run(client._call('create_basket',json.loads(sys.argv[1]),BasketReceipt)).model_dump_json())",
            payload,
        )
        return json.loads(result)

    saved = replay()
    assert [item["quantity"] for item in saved["items"]] == [2.0, 1.0]
    assert saved["basket_url"] == confirmed["basket_url"]
    assert not json.loads(compose("ps", "--format", "json", "catalogue"))["Publishers"]
    catalogue_id = compose("ps", "-q", "catalogue").strip()
    env["VKUSVILL_MCP_URL"] = "http://127.0.0.1:9/mcp"
    compose("up", "-d", "--no-deps", "--force-recreate", "--wait", "--wait-timeout", "45", "catalogue")
    assert compose("ps", "-q", "catalogue").strip() != catalogue_id
    assert replay() == saved
    assert not send("Найди продукт яблоко")["assistant_message"]["allowed"]
    assert decide(action_id, "confirm").json() == confirmed
    print(f"Live catalogue: search, card, nutrition, two products, reject/replay, no published port, "
          f"volume after recreation and upstream outage OK (live API sequence: {elapsed:.2f} s)")


def verify_catalogue_outage(compose, client, api):
    user_id = client.get(api + "/auth/me").raise_for_status().json()["user_id"]
    dialog_id = client.post(api + "/api/dialogs", json={"persona": "nutri"}).raise_for_status().json()["id"]
    path = api + "/api/dialogs/" + dialog_id
    result = client.post(path + "/messages", json={"message": "Корзина: овсяные хлопья 400 г"})
    assert not result.raise_for_status().json()["assistant_message"]["allowed"]
    assert client.get(path + "/actions").json() == []

    action_id = str(uuid4())
    action = {
        "id": action_id, "kind": "create_basket", "title": "Тест недоступности каталога", "description": "",
        "status": "pending", "is_demo": False,
        "basket_items": [{"product_id": "1", "name": "Проверочный продукт", "grams": 100}],
    }
    # Seed a synthetic preview in the disposable DB to exercise confirmation during a fresh outage.
    compose(
        "exec", "-T", "api", "python", "-c",
        "import json,os,sqlite3,sys; from uuid import UUID; from backend.schemas import ActionProposal; "
        "from backend.account_data import AccountDataStore; "
        "from backend.storage import DialogStore; db=sqlite3.connect(os.environ['DATABASE_PATH']); "
        "action=json.loads(sys.argv[2]); action['basket_account_revision']=AccountDataStore(db,sys.argv[3]).profile()[1]; "
        "db.execute('BEGIN'); DialogStore(db,sys.argv[3]).insert_action(UUID(sys.argv[1]),"
        "ActionProposal.model_validate(action)); db.commit()",
        dialog_id, json.dumps(action, ensure_ascii=False), user_id,
    )
    decision = path + f"/actions/{action_id}/decision"
    first = client.put(decision, json={"decision": "confirm"}).raise_for_status().json()
    assert first["status"] == "unknown" and "basket_url" not in first
    assert client.put(decision, json={"decision": "confirm"}).json() == first
    print("Catalogue outage: no preview from failed reads and no automatic retry after confirmation")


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
                          .replace("context: .", f'context: "{root}"')
                          .replace("file: ./.secrets/", "file: ./"))
        cmd = ["docker", "compose", "-p", "nutri-check-" + uuid4().hex[:12], "-f", str(config)]
        live_catalogue = os.getenv("NUTRI_VERIFY_VKUSVILL") == "1"
        env = dict(os.environ, NUTRI_PORT="0", NUTRI_BIND_HOST="127.0.0.1", API_USERNAME="test",
                   REQUIRE_API_AUTH="false",
                   PUBLIC_ORIGIN="https://nutri.invalid", FRONTEND_URL="", CORS_ORIGINS="",
                   YANDEX_CLIENT_ID="fixture", YANDEX_REDIRECT_URI="", SESSION_TTL_SECONDS="600",
                   MCP_URL="http://catalogue:8123/mcp", VKUSVILL_MCP_URL="http://127.0.0.1:9/mcp",
                   MCP_TIMEOUT_SECONDS="40", CATALOGUE_BASKET_TIMEOUT_SECONDS="35", VKUSVILL_TIMEOUT_SECONDS="12",
                   LLM_MODE="offline", OPENAI_BASE_URL="",
                   AGENT_MAX_STEPS="2", API_REQUESTS_PER_MINUTE="60")
        if live_catalogue:
            env["VKUSVILL_MCP_URL"] = "https://mcp.vkusvill.ru/mcp"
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
                memory_reply = send("Запомни: тренируюсь утром")
                assert "нужна модель" in memory_reply["content"]
                entry = dict(id=str(uuid4()), date="2026-01-01", name="Жим штанги лёжа",
                             kind="strength", value=40, secondary="3 × 5")
                saved = client.put(api + "/api/account-data/journal", json=entry).raise_for_status().json()
                for operation in (("restart", "api"),
                                  ("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "120")):
                    compose(*operation)
                    compose("up", "-d", "--no-recreate", "--wait", "--wait-timeout", "120")
                    api = base()
                    assert client.get(api + "/auth/me").json() == account
                    assert client.get(api + path).status_code == 200
                    history = client.get(api + path + "/messages").json()
                    assert len(history) == 6 and history[3] == joint
                    assert client.get(api + path + "/memory").json() == []
                    assert client.get(api + path + "/actions").json() == []
                    assert client.get(api + "/api/account-data").json()["journal"] == [saved]
                if live_catalogue:
                    verify_live_catalogue(compose, env, client, api)
                verify_catalogue_outage(compose, client, api)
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
        except Exception:
            print(compose("logs", "--tail", "30", "api", "catalogue"))
            raise
        finally:
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()
