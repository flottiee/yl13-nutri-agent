"""Run from repo root. Uses an isolated Compose project and disposable volumes."""
import os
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
        password = secrets.token_hex(24)
        (work / "api_password").write_text(password)
        (work / "openai_api_key").touch()
        config = work / "compose.yaml"
        config.write_text((root / "compose.yaml").read_text()
                          .replace("build: .", f'build: "{root}"')
                          .replace("file: ./.secrets/", "file: ./"))
        cmd = ["docker", "compose", "-p", "nutri-check-" + uuid4().hex[:12], "-f", str(config)]
        env = dict(os.environ, NUTRI_PORT="0", NUTRI_BIND_HOST="127.0.0.1", API_USERNAME="test",
                   MCP_URL="", OPENAI_BASE_URL="", AGENT_MAX_STEPS="2", API_REQUESTS_PER_MINUTE="60")
        def compose(*args):
            return subprocess.check_output(cmd + list(args), text=True, env=env)

        def base():
            return "http://" + compose("port", "api", "8000").strip()

        try:
            compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
            with httpx.Client(auth=("test", password), timeout=30) as client:
                api = base()
                assert client.get(api + "/api/health").is_success
                path = "/api/dialogs/" + client.post(api + "/api/dialogs").json()["id"]
                def send(text):
                    res = client.post(api + path + "/messages", json={"message": text})
                    res.raise_for_status()
                    return res.json()["assistant_message"]
                reply = send("Составь рацион на день")
                assert "Офлайн" in reply["content"] and reply["sources"]
                pdf = client.get(api + reply["sources"][0]["url"], headers={"Range": "bytes=0-4"})
                assert pdf.content[:5] == b"%PDF-"
                send("Запомни: тренируюсь утром")
                action, = client.get(api + path + "/actions").json()
                assert client.put(api + path + f"/actions/{action['id']}/decision",
                                  json={"decision":"confirm"}).json()["status"] == "confirmed"
                compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "120")
                api = base()
                assert len(client.get(api + path + "/messages").json()) == 4
                item, = client.get(api + path + "/memory").json()
                assert item["content"] == "тренируюсь утром"
                print("Compose: health, offline RAG, PDF, history and confirmed memory after recreation OK")
        finally:
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    main()
