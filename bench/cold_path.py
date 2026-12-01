import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

root = Path(__file__).resolve().parents[1]
load_dotenv(root / ".env")
port = 8011
base = f"http://127.0.0.1:{port}"
log_path = root / "bench" / "cold_path_server.log"
out_path = root / "bench" / "cold_path.json"
log_path.parent.mkdir(parents=True, exist_ok=True)
env = dict(os.environ)
env.update(
    PYTHONUNBUFFERED="1",
    DISABLE_WARMUP="0",
    WEB_ORIGIN=f"http://127.0.0.1:{port}",
)
env.setdefault("INVITE_CODE", "cold-path-invite")
env.setdefault("TOKEN_SECRET", "cold-path-secret")
command = [
    sys.executable,
    "-m",
    "uvicorn",
    "backend.api:app",
    "--host",
    "127.0.0.1",
    "--port",
    str(port),
    "--no-access-log",
]

process = None
result = {"status": "failed", "port": port}
client = httpx.Client(timeout=10.0)

try:
    with log_path.open("wb") as log:
        start = time.perf_counter()
        process = subprocess.Popen(command, cwd=root, env=env, stdout=log, stderr=log)
        first_health = None
        ready_at = None
        deadline = start + 240.0
        while time.perf_counter() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"api exited with {process.returncode}")
            requested = time.perf_counter()
            try:
                response = client.get(f"{base}/health", timeout=1.5)
                body = response.json()
            except Exception:
                time.sleep(0.1)
                continue
            latency_ms = round((time.perf_counter() - requested) * 1000, 1)
            if first_health is None:
                first_health = {
                    "latency_ms": latency_ms,
                    "ok": body.get("ok"),
                    "ready": body.get("ready"),
                    "since_start_ms": round((time.perf_counter() - start) * 1000, 1),
                }
            if body.get("ok") is not True:
                raise RuntimeError("health returned ok=false")
            if body.get("ready") is True:
                ready_at = time.perf_counter()
                break
            time.sleep(0.1)
        if ready_at is None:
            raise RuntimeError("warmup timeout")

        login_started = time.perf_counter()
        bench_email = env.get("BENCH_EMAIL", "cold-path@example.com")
        bench_password = env.get("BENCH_PASSWORD", "cold-path-password")
        login = client.post(
            f"{base}/auth/register",
            json={
                "email": bench_email,
                "password": bench_password,
                "invite_code": env.get("INVITE_CODE", ""),
            },
        )
        if login.status_code == 409:
            login = client.post(
                f"{base}/auth/login",
                json={"email": bench_email, "password": bench_password},
            )
        if login.status_code not in (200, 201):
            raise RuntimeError(f"login status {login.status_code}")
        token = login.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        logged_in_at = time.perf_counter()
        stats = client.get(f"{base}/stats", headers=headers).json()

        chat_started = time.perf_counter()
        first_token_at = None
        done_at = None
        events = []
        with client.stream(
            "POST",
            f"{base}/chat",
            headers={**headers, "Accept": "text/event-stream"},
            json={
                "question": "What is the travel policy for international trips?",
                "history": [],
                "k": 4,
            },
        ) as response:
            if response.status_code in (401, 404, 429):
                raise RuntimeError(f"provider/chat status {response.status_code}")
            if response.status_code != 200:
                raise RuntimeError(f"chat status {response.status_code}")
            event = None
            data_lines = []
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line.split(":", 1)[1].strip()
                    data_lines = []
                elif line.startswith("data:"):
                    data_lines.append(line.split(":", 1)[1].strip())
                elif not line and event:
                    raw = "\n".join(data_lines)
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        data = raw
                    events.append({"event": event, "data": data})
                    if event == "token" and first_token_at is None:
                        first_token_at = time.perf_counter()
                    if event == "done":
                        done_at = time.perf_counter()
                    if event == "error":
                        raise RuntimeError("chat stream error event")
                    event = None
                    data_lines = []

        if first_token_at is None or done_at is None:
            raise RuntimeError("chat stream did not complete")

        result = {
            "status": "ok",
            "first_health": first_health,
            "server_start_to_ready_ms": round((ready_at - start) * 1000, 1),
            "server_start_to_login_ms": round((logged_in_at - start) * 1000, 1),
            "server_start_to_first_token_ms": round((first_token_at - start) * 1000, 1),
            "server_start_to_done_ms": round((done_at - start) * 1000, 1),
            "chat_ttft_ms": round((first_token_at - chat_started) * 1000, 1),
            "chat_total_ms": round((done_at - chat_started) * 1000, 1),
            "token_events": sum(1 for item in events if item["event"] == "token"),
            "source_events": sum(1 for item in events if item["event"] == "sources"),
            "calls_today_before": stats.get("calls_today"),
            "calls_today_after": client.get(f"{base}/stats", headers=headers).json().get("calls_today"),
            "cohere_chat_calls": 1,
            "llamaparse_calls": 0,
            "provider_status_seen": [],
        }
except Exception as exc:
    result["status"] = "failed"
    result["error"] = f"{type(exc).__name__}: {exc}"
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    client.close()

out_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, indent=2))
if result["status"] != "ok":
    raise SystemExit(1)
