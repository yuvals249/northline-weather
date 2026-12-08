"""Docker Compose smoke test (D50, D51): build the image, start the stack and check it answers.

Skipped by default (it needs a running Docker daemon and network access to build); run it with
`uv run pytest -m docker`. It never reads `.env`: compose gets a throwaway copy of `.env.example`
with only the tokens (and a free port) filled in, the README's three-step path, through
`--env-file` (interpolation) and `NORTHLINE_ENV_FILE` (the service's `env_file`), and the
subprocess gets a minimal environment, so no key from the caller's shell reaches compose. It has
no xAI key, so it also checks the reviewer path without one: the assistant is disabled and
everything else works. `POST /v1/ask` stops before any request to xAI.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from northline.config import load_config
from northline.snapshot import current_snapshot, open_snapshot

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "northline-smoke"
TOKEN = "smoke-token-not-a-secret"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Stack:
    def __init__(self, env_file: Path, port: int):
        self.env_file, self.port = env_file, port
        keep = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")
        self.proc_env = {k: os.environ[k] for k in keep if k in os.environ} | {"NORTHLINE_ENV_FILE": str(env_file)}

    def compose(self, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
        cmd = ["docker", "compose", "-p", PROJECT, "--env-file", str(self.env_file), *args]
        return subprocess.run(cmd, cwd=ROOT, env=self.proc_env, capture_output=True, text=True, timeout=timeout)

    def exec(self, *args: str) -> subprocess.CompletedProcess:
        return self.compose("exec", "-T", "app", *args, timeout=60)

    def get(self, path: str, token: str | None = None, body: dict | None = None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, resp.headers.get("content-type", ""), resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("content-type", ""), exc.read().decode()


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        pytest.skip("Docker is not installed or its daemon is not running")
    # The README path on a copy of the real template: fill in the tokens, nothing else. The port
    # line is uncommented only so the test cannot clash with a server already on 8000.
    template = (ROOT / ".env.example").read_text()
    port = _free_port()
    edits = {
        "NORTHLINE_TOKENS=<user:token,user:token>": f"NORTHLINE_TOKENS=smoke:{TOKEN}",
        "# NORTHLINE_PORT=<port>": f"NORTHLINE_PORT={port}",
    }
    for old, new in edits.items():
        assert template.count(old) == 1, f".env.example no longer has the line {old!r}"
        template = template.replace(old, new)
    env_file = tmp_path_factory.mktemp("compose") / "smoke.env"
    env_file.write_text(template)
    s = Stack(env_file, port)
    up = s.compose("up", "--build", "--detach", "--wait", "--wait-timeout", "180")
    try:
        assert up.returncode == 0, up.stderr[-3000:]
        yield s
    finally:
        s.compose("down", "--volumes", "--remove-orphans", timeout=180)


def test_the_container_is_healthy_and_serves_the_committed_snapshot_and_config(stack):
    ps = stack.compose("ps", "--format", "json")
    rows = [json.loads(line) for line in ps.stdout.splitlines() if line.strip()]
    assert [r["Health"] for r in rows] == ["healthy"]
    status, _, body = stack.get("/healthz")
    health = json.loads(body)
    snapshots = ROOT / "data" / "snapshots"
    sid = current_snapshot(snapshots)
    assert status == 200 and health["status"] == "ok"
    assert health["snapshot_id"] == sid
    assert health["data_as_of"] == open_snapshot(snapshots / sid).data_as_of
    assert health["config_version"] == load_config(ROOT / "config").version


def test_sign_in_rankings_and_csv_work(stack):
    assert stack.get("/v1/meta")[0] == 401
    assert stack.get("/v1/meta", token="wrong")[0] == 401
    status, _, body = stack.get("/v1/meta", token=TOKEN)
    assert status == 200 and len(json.loads(body)["hubs"]) == 12
    status, _, body = stack.get("/v1/rankings/winter?region=midwest", token=TOKEN)
    assert status == 200 and json.loads(body)["rows"]
    status, ctype, body = stack.get("/v1/rankings/winter.csv", token=TOKEN)
    assert status == 200 and ctype.startswith("text/csv") and body.count("\n") > 12


def test_without_a_key_the_assistant_is_disabled_and_says_so(stack):
    logs = stack.compose("logs", "app").stdout
    assert "XAI_API_KEY is not set, so the assistant is disabled" in logs
    assert "1 user(s) can sign in" in logs and TOKEN not in logs
    status, _, body = stack.get("/v1/ask", token=TOKEN, body={"question": "Which Midwest hubs get hit worst in winter?"})
    answer = json.loads(body)
    assert status == 200 and answer["narrative_source"] == "template"
    assert "could not answer this question with the assistant" in answer["narrative"]


def test_the_audit_log_is_written_to_the_named_volume_without_the_token(stack):
    stack.get("/v1/ask", token=TOKEN, body={"question": "Which hubs get the most snow?"})
    listing = stack.exec("ls", "/app/var/audit")
    assert listing.returncode == 0 and listing.stdout.strip().endswith(".jsonl")
    content = stack.exec("sh", "-c", "cat /app/var/audit/*.jsonl").stdout
    records = [json.loads(line) for line in content.splitlines() if line.strip()]
    assert records and all(r["user_id"] == "smoke" and r["provider_error"] for r in records)
    assert TOKEN not in content
    volumes = subprocess.run(["docker", "volume", "ls", "--format", "{{.Name}}"], capture_output=True, text=True).stdout
    assert f"{PROJECT}_audit" in volumes.split()


def test_the_container_runs_hardened_without_secrets_in_the_image(stack):
    assert stack.exec("id", "-u").stdout.strip() == "10001"
    assert stack.exec("test", "-e", "/app/.env").returncode != 0
    assert stack.exec("printenv", "XAI_API_KEY").returncode != 0
    assert stack.exec("touch", "/app/data/snapshots/x").returncode != 0  # read-only mount
    assert stack.exec("touch", "/app/config/x").returncode != 0
    assert stack.exec("touch", "/app/x").returncode != 0  # read-only root filesystem
    image_env = subprocess.run(
        ["docker", "image", "inspect", "northline-weather:local", "--format", "{{json .Config.Env}}"],
        capture_output=True,
        text=True,
    ).stdout
    assert "XAI_API_KEY" not in image_env and "NORTHLINE_TOKENS" not in image_env


def test_serve_stops_without_tokens_naming_the_variable(stack):
    run = stack.compose("run", "--rm", "--no-deps", "-e", "NORTHLINE_TOKENS=", "app", timeout=120)
    assert run.returncode == 2
    assert "configuration error: NORTHLINE_TOKENS is not set" in run.stderr + run.stdout
