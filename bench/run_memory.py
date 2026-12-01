import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MICROSECONDS = 100000


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {result.stderr.strip()}")
    return result


def parse_mb(value: str) -> float:
    token = value.strip().split()[0]
    if token.endswith("MiB"):
        return float(token[:-3])
    if token.endswith("GiB"):
        return float(token[:-3]) * 1024
    if token.endswith("MB"):
        return float(token[:-2])
    if token.endswith("GB"):
        return float(token[:-2]) * 1024
    return float(token)


def request_json(base: str, path: str, method: str = "GET", payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def login(base: str) -> str:
    email = os.getenv("BENCH_EMAIL", "bench@example.com")
    password = os.getenv("BENCH_PASSWORD", "bench-only-pass")
    invite = os.getenv("BENCH_INVITE", "bench-invite")
    try:
        return request_json(
            base,
            "/auth/register",
            "POST",
            {"email": email, "password": password, "invite_code": invite},
        )["token"]
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
        return request_json(
            base, "/auth/login", "POST", {"email": email, "password": password}
        )["token"]


def upload(base: str, token: str, payload: bytes) -> dict:
    boundary = "----ragbenchboundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="files"; filename="bench_40.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode("utf-8")
    body += payload + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        base + "/documents",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.loads(response.read().decode("utf-8"))[0]


def make_payload() -> bytes:
    blocks = []
    for index in range(40):
        body = (
            f"Section {index + 1}. The fictional policy number is BENCH-{index + 1:03d}. "
            "This synthetic text exists only to create a measurable forty-chunk ingest workload. "
            "It contains no customer information and no production secrets. "
        )
        blocks.append(body * 4)
    return "\n\n".join(blocks).encode("utf-8")


class StatsSampler:
    def __init__(self, name: str):
        self.name = name
        self.samples: list[float] = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self.stop.is_set():
            result = run(
                ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", self.name],
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                try:
                    self.samples.append(parse_mb(result.stdout))
                except ValueError:
                    pass
            self.stop.wait(0.5)

    def start(self) -> None:
        self.thread.start()

    def finish(self) -> list[float]:
        self.stop.set()
        self.thread.join(timeout=5)
        return self.samples


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="rag-chatbot-free:latest")
    parser.add_argument("--label", default="free")
    parser.add_argument("--memory", default="512m")
    parser.add_argument("--cpu-quota", type=int, default=MICROSECONDS // 10)
    parser.add_argument("--cpu-period", type=int, default=MICROSECONDS)
    parser.add_argument("--out-dir", default=str(ROOT / "bench" / "reports"))
    parser.add_argument("--skip-upload", action="store_true")
    parser.add_argument("--queries", type=int, default=10)
    parser.add_argument("--env-file")
    parser.add_argument("--override", action="append", default=[], metavar="KEY=VALUE")
    args = parser.parse_args()

    name = f"ragbench-{args.label}-{int(time.time())}"
    env = {
        "INVITE_CODE": os.getenv("BENCH_INVITE", "bench-invite"),
        "TOKEN_SECRET": os.getenv("BENCH_SECRET", "bench-only-secret"),
        "WEB_ORIGIN": "http://localhost:3000",
        "DISABLE_WARMUP": "1",
    }
    if not args.env_file:
        env["COHERE_API_KEY"] = "bench-only-not-used"
    for item in args.override:
        key, separator, value = item.partition("=")
        if not separator or not key:
            raise SystemExit(f"invalid override: {item}")
        env[key] = value
    command = [
        "docker", "run", "-d", "--name", name,
        "--memory", args.memory,
        "--cpu-quota", str(args.cpu_quota),
        "--cpu-period", str(args.cpu_period),
        "-p", "127.0.0.1::8000",
    ]
    if args.env_file:
        command.extend(["--env-file", args.env_file])
    for key, value in env.items():
        command.extend(["-e", f"{key}={value}"])
    command.append(args.image)

    size_raw = run(["docker", "image", "inspect", args.image, "--format", "{{.Size}}"]).stdout
    image_size_mb = round(int(size_raw.strip()) / 1024 / 1024, 1)
    run(command)
    base = ""
    ready_s = 0.0
    idle_mb = 0.0
    peak_mb = 0.0
    status = ""
    report = {}
    try:
        port_raw = run(["docker", "port", name, "8000/tcp"]).stdout.strip().splitlines()[-1]
        port = int(port_raw.rsplit(":", 1)[-1])
        base = f"http://127.0.0.1:{port}"
        started = time.perf_counter()
        last_error = None
        while time.perf_counter() - started < 180:
            try:
                health = request_json(base, "/health")
                if health.get("ready"):
                    ready_s = round(time.perf_counter() - started, 2)
                    break
            except Exception as exc:
                last_error = exc
            time.sleep(1)
        else:
            raise RuntimeError(f"health never became ready: {last_error}")

        idle_mb = parse_mb(
            run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name]).stdout
        )
        upload_s = 0.0
        status = "baked_seed"
        observed = []
        if not args.skip_upload:
            token = login(base)
            payload = make_payload()
            sampler = StatsSampler(name)
            sampler.start()
            upload_started = time.perf_counter()
            document = upload(base, token, payload)
            doc_id = document["id"]
            status = document["status"]
            deadline = time.perf_counter() + 300
            while time.perf_counter() < deadline:
                rows = request_json(base, "/documents", token=token)
                match = next((row for row in rows if row["id"] == doc_id), None)
                if match:
                    status = match["status"]
                    if status in ("ready", "failed"):
                        break
                time.sleep(1)
            upload_s = round(time.perf_counter() - upload_started, 2)
            observed.extend(sampler.finish())

        query_code = (
            "import json,os,statistics,time;"
            "from src import chain;"
            "n=int(os.getenv('QUERY_COUNT','10'));"
            "s=chain.get_vectorstore();"
            "r=[];"
            "exec('for i in range(n):\\n t=time.perf_counter();s.similarity_search(\"Who is the CISO?\",k=4);r.append((time.perf_counter()-t)*1000)');"
            "print(json.dumps({'p50':round(statistics.median(r),1),'p95':round(sorted(r)[max(0,min(len(r)-1,int(len(r)*0.95)-1))],1)}))"
        )
        query_sampler = StatsSampler(name)
        query_sampler.start()
        query_raw = run(
            ["docker", "exec", "-e", f"QUERY_COUNT={args.queries}", name, "python", "-c", query_code]
        ).stdout.strip()
        observed.extend(query_sampler.finish())
        peak_mb = round(max(observed) if observed else idle_mb, 1)
        latency = json.loads(query_raw.splitlines()[-1])
        state_raw = run(
            ["docker", "inspect", name, "--format", "{{.State.Status}}"], check=False
        ).stdout.strip()
        report = {
            "label": args.label,
            "image": args.image,
            "image_size_mb": image_size_mb,
            "memory_limit": args.memory,
            "cpu_quota": args.cpu_quota,
            "cpu_period": args.cpu_period,
            "health_ready_s": ready_s,
            "idle_rss_mb": round(idle_mb, 1),
            "peak_rss_mb": peak_mb,
            "ingest_s": upload_s,
            "ingest_status": status,
            "queries": args.queries,
            "query_p50_ms": latency["p50"],
            "query_p95_ms": latency["p95"],
            "oom": state_raw in ("exited", "dead") or status == "failed",
        }
    finally:
        run(["docker", "rm", "-f", name], check=False)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"perf-{args.label}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
