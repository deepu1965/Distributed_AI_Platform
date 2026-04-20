#!/usr/bin/env python3
# system/scripts/upload_api.py
# ─────────────────────────────────────────────
# FastAPI backend for the App Upload UI.
#
# Run:
#   uvicorn system.scripts.upload_api:app --host 0.0.0.0 --port 8001 --reload
#
# Endpoints:
#   GET  /              → serves the upload UI (upload.html)
#   GET  /apps          → lists existing app names
#   GET  /apps/status   → app dashboard status + active count
#   POST /upload-app    → validates, deploys, and packages a zipped app
#   POST /submit-app    → submit task and wait for result
#   GET  /task-result/{task_id} → fetch result by task_id
#   POST /run-app       → submit task to master and return result
# ─────────────────────────────────────────────

import json
import logging
import os
import threading
from urllib.parse import urlparse, urlunparse
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from system.packager.packager import package, read_app_yaml
from system.runtime.deployment import resolve_app_runtime_env_keys

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
MASTER_API_URL = os.environ.get("MASTER_API_URL", "http://localhost:8000").rstrip("/")
AUTH_ENABLED = os.environ.get("PLATFORM_AUTH_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
STATIC_MASTER_BEARER_TOKEN = os.environ.get("MASTER_API_BEARER_TOKEN", "").strip()
MASTER_API_URL_CANDIDATES = []
COMPOSE_FILE = os.path.join(REPO_ROOT, "infra", "docker-compose.yml")

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("upload_api")

app = FastAPI(title="Distributed Agent Platform — App Uploader")
_app_manual_status: dict[str, bool] = {}
_app_manual_status_lock = threading.Lock()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _docker_compose_cmd():
    if shutil.which("docker"):
        probe = subprocess.run(
            ["docker", "compose", "version"],
            cwd=REPO_ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if probe.returncode == 0:
            return ["docker", "compose"]

    if shutil.which("docker-compose"):
        return ["docker-compose"]

    return None


def _runtime_start(build: bool = False):
    compose_cmd = _docker_compose_cmd()
    if not compose_cmd:
        return {
            "status": "error",
            "detail": "Docker compose is not available on this host",
        }

    cmd = [*compose_cmd, "-f", COMPOSE_FILE, "up"]
    if build:
        cmd.append("--build")
    cmd.append("-d")

    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        return {
            "status": "error",
            "detail": proc.stderr.strip() or proc.stdout.strip() or "Failed to start runtime",
        }
    return {
        "status": "ok",
        "detail": "Runtime started",
    }


def _runtime_stop():
    compose_cmd = _docker_compose_cmd()
    if not compose_cmd:
        return {
            "status": "error",
            "detail": "Docker compose is not available on this host",
        }

    proc = subprocess.run(
        [*compose_cmd, "-f", COMPOSE_FILE, "down"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return {
            "status": "error",
            "detail": proc.stderr.strip() or proc.stdout.strip() or "Failed to stop runtime",
        }
    return {
        "status": "ok",
        "detail": "Runtime stopped",
    }


def _runtime_services_status():
    compose_cmd = _docker_compose_cmd()
    if not compose_cmd:
        return {
            "docker_available": False,
            "services_running": [],
            "detail": "Docker compose is not available on this host",
        }

    proc = subprocess.run(
        [*compose_cmd, "-f", COMPOSE_FILE, "ps", "--services", "--status", "running"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return {
            "docker_available": True,
            "services_running": [],
            "detail": proc.stderr.strip() or proc.stdout.strip() or "Unable to fetch service status",
        }

    services = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return {
        "docker_available": True,
        "services_running": services,
        "detail": "ok",
    }


def _is_master_reachable() -> bool:
    resolved = _resolve_master_api_url()
    if not resolved:
        return False

    req = urllib.request.Request(f"{resolved}/openapi.json", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=3) as res:
            return res.status == 200
    except Exception:
        return False


def _replace_host(base_url: str, new_host: str) -> str:
    parsed = urlparse(base_url)
    host = parsed.hostname
    if not host:
        return base_url

    netloc = parsed.netloc.replace(host, new_host, 1)
    return urlunparse(parsed._replace(netloc=netloc)).rstrip("/")


def _build_master_url_candidates(configured_url: str) -> list[str]:
    parsed = urlparse(configured_url)
    host = parsed.hostname

    candidates = [configured_url.rstrip("/")]
    if host == "master":
        candidates.append(_replace_host(configured_url, "localhost"))
        candidates.append(_replace_host(configured_url, "127.0.0.1"))
    elif host in {"localhost", "127.0.0.1"}:
        candidates.append(_replace_host(configured_url, "master"))

    seen = set()
    deduped = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            deduped.append(candidate)
    return deduped


def _resolve_master_api_url() -> str | None:
    for candidate in MASTER_API_URL_CANDIDATES:
        req = urllib.request.Request(f"{candidate}/openapi.json", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=3) as res:
                if res.status == 200:
                    return candidate
        except Exception:
            continue
    return None


def _require_master_api_url() -> str:
    resolved = _resolve_master_api_url()
    if resolved:
        return resolved

    raise HTTPException(
        status_code=503,
        detail=(
            "Master API is not reachable. Tried: "
            f"{', '.join(MASTER_API_URL_CANDIDATES)}. "
            "Start docker services for master/workers and retry."
        ),
    )


# ── Serve UI ─────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def serve_login_ui():
    html_path = os.path.join(os.path.dirname(__file__), "login.html")
    with open(html_path, "r") as f:
        return f.read()


@app.get("/console", response_class=HTMLResponse)
async def serve_console_ui():
    html_path = os.path.join(os.path.dirname(__file__), "upload.html")
    with open(html_path, "r") as f:
        return f.read()


# ── List existing apps ────────────────────────

@app.get("/apps")
async def list_apps():
    apps = _list_app_names()
    return {"apps": apps}


@app.get("/apps/status")
async def apps_status(authorization: str | None = Header(default=None)):
    app_rows = []
    token = _parse_bearer_token(authorization)
    for app_name in _list_app_names():
        cfg = _read_app_config_safe(app_name)
        app_cfg = cfg.get("app", cfg)
        executable_path = _resolve_executable_path(app_name)
        lifecycle_running = False
        lifecycle_known = False

        try:
            master_api_url = _resolve_master_api_url()
            if master_api_url:
                lifecycle = _http_get_json(
                    f"{master_api_url}/apps/{app_name}/lifecycle",
                    headers=_authorization_headers(token),
                )
                lifecycle_known = True
                workers = lifecycle.get("workers", []) if isinstance(lifecycle, dict) else []
                lifecycle_running = any(
                    isinstance(worker, dict) and worker.get("status") == "running"
                    for worker in workers
                )
        except Exception:
            lifecycle_known = False
            lifecycle_running = False

        with _app_manual_status_lock:
            manually_active = _app_manual_status.get(app_name, True)

        runtime_active = lifecycle_running if lifecycle_known else bool(executable_path)
        is_active = bool(manually_active and runtime_active)

        app_rows.append(
            {
                "app_name": app_name,
                "default_agent": app_cfg.get("default_agent", "planner"),
                "entry_point": app_cfg.get("entry_point", "main:app"),
                "packaged": bool(executable_path),
                "active": is_active,
                "executable_path": executable_path,
                "runtime_env_keys": resolve_app_runtime_env_keys(app_name),
            }
        )

    active_count = sum(1 for row in app_rows if row["active"])
    runtime_status = _runtime_services_status()
    resolved_master_api_url = _resolve_master_api_url()
    return {
        "apps": app_rows,
        "active_count": active_count,
        "total_count": len(app_rows),
        "master_api_url": resolved_master_api_url or MASTER_API_URL,
        "master_api_url_configured": MASTER_API_URL,
        "master_reachable": bool(resolved_master_api_url),
        "runtime": runtime_status,
    }


class RuntimeStartRequest(BaseModel):
    build: bool = False


class PackageAppRequest(BaseModel):
    app_name: str


class LoginRequest(BaseModel):
    username: str
    password: str


class AppStatusRequest(BaseModel):
    active: bool


def _parse_bearer_token(authorization: str | None) -> str:
    if not authorization:
        return ""
    prefix = "bearer "
    lowered = authorization.lower()
    if not lowered.startswith(prefix):
        return ""
    return authorization[len(prefix):].strip()


def _authorization_headers(token: str | None = None) -> dict:
    auth_token = (token or "").strip() or STATIC_MASTER_BEARER_TOKEN
    if not auth_token:
        return {}
    return {"Authorization": f"Bearer {auth_token}"}


def _require_upload_auth(authorization: str | None = Header(default=None)) -> dict:
    if not AUTH_ENABLED:
        return {"username": "auth-disabled"}

    token = _parse_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")

    master_api_url = _require_master_api_url()
    _http_get_json(f"{master_api_url}/auth/validate", headers=_authorization_headers(token))
    return {"token": token}


@app.post("/auth/login")
async def auth_login(request: LoginRequest):
    master_api_url = _require_master_api_url()
    response = _http_post_json(
        f"{master_api_url}/auth/login",
        {"username": request.username, "password": request.password},
    )
    logger.info("auth login proxied for user=%s", request.username)
    return response


@app.get("/runtime/status")
async def runtime_status():
    status_info = _runtime_services_status()
    resolved_master_api_url = _resolve_master_api_url()
    status_info["master_api_url"] = resolved_master_api_url or MASTER_API_URL
    status_info["master_api_url_configured"] = MASTER_API_URL
    status_info["master_reachable"] = bool(resolved_master_api_url)
    return status_info


@app.post("/runtime/start")
async def runtime_start(request: RuntimeStartRequest, _session: dict = Depends(_require_upload_auth)):
    result = _runtime_start(build=request.build)
    if result.get("status") != "ok":
        raise HTTPException(status_code=500, detail=result.get("detail", "Failed to start runtime"))

    # Give orchestrator a short warm-up window before status checks.
    time.sleep(2)
    resolved_master_api_url = _resolve_master_api_url()
    return {
        "status": "started",
        "master_api_url": resolved_master_api_url or MASTER_API_URL,
        "master_api_url_configured": MASTER_API_URL,
        "master_reachable": bool(resolved_master_api_url),
        "runtime": _runtime_services_status(),
    }


@app.post("/runtime/stop")
async def runtime_stop(_session: dict = Depends(_require_upload_auth)):
    result = _runtime_stop()
    if result.get("status") != "ok":
        raise HTTPException(status_code=500, detail=result.get("detail", "Failed to stop runtime"))
    return {
        "status": "stopped",
    }


@app.post("/package-app")
async def package_app(request: PackageAppRequest, _session: dict = Depends(_require_upload_auth)):
    app_name = request.app_name.strip().lower()
    if not app_name:
        raise HTTPException(status_code=400, detail="app_name is required")

    if app_name not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_name}' not found")

    try:
        binary_path, manifest_path = package(app_name)
    except SystemExit as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Packaging failed for '{app_name}'. "
                f"Packager exited with code: {exc.code}"
            ),
        )

    return {
        "status": "packaged",
        "app_name": app_name,
        "binary_path": binary_path,
        "manifest_path": manifest_path,
    }


# ── Upload endpoint ────────────────────────────

@app.post("/upload-app")
async def upload_app(
    app_name: str = Form(...),
    zip_file: UploadFile = File(...),
    _session: dict = Depends(_require_upload_auth),
):
    # ── 1. Basic format validation ────────────
    app_name = app_name.strip().lower()

    if not app_name:
        raise HTTPException(status_code=400, detail="App name cannot be empty.")

    safe_name = app_name.replace("_", "").replace("-", "")
    if not safe_name.isalnum():
        raise HTTPException(
            status_code=400,
            detail="App name may only contain letters, digits, underscores, or hyphens.",
        )

    if not zip_file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Uploaded file must be a .zip archive.")

    # ── 2. Check for name collision ───────────
    app_dir = os.path.join(REPO_ROOT, "apps", app_name)
    if os.path.exists(app_dir):
        raise HTTPException(
            status_code=409,
            detail=f"An app named '{app_name}' already exists. Please upload with a different name.",
        )

    # ── 3. Unzip into temp dir ─────────────────
    with tempfile.TemporaryDirectory() as tmpdir:
        zip_path = os.path.join(tmpdir, "upload.zip")
        content = await zip_file.read()

        with open(zip_path, "wb") as f:
            f.write(content)

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(tmpdir)
        except zipfile.BadZipFile:
            raise HTTPException(status_code=400, detail="The uploaded file is not a valid zip archive.")

        # ── 4. Locate the app root inside the zip ─
        extracted_root = _find_app_root(tmpdir, app_name)

        # ── 5. Validate required files ────────────
        required = ["main.py", "__init__.py", f"{app_name}.yaml"]
        missing = [
            r for r in required
            if not os.path.exists(os.path.join(extracted_root, r))
        ]

        if missing:
            discovered = sorted(os.listdir(extracted_root)) if os.path.isdir(extracted_root) else []
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        f"Missing required file(s): {', '.join(missing)}. "
                        f"Your zip must contain: main.py, __init__.py, {app_name}.yaml"
                    ),
                    "app_name": app_name,
                    "extracted_root": extracted_root,
                    "missing": missing,
                    "discovered_root_files": discovered,
                },
            )

        # ── 6. Deploy files ───────────────────────
        os.makedirs(app_dir, exist_ok=True)
        yaml_dest_dir = os.path.join(REPO_ROOT, "config", "application")
        os.makedirs(yaml_dest_dir, exist_ok=True)

        files_deployed = []

        for item in os.listdir(extracted_root):
            src = os.path.join(extracted_root, item)

            if item == f"{app_name}.yaml":
                # YAML → config/application/
                dest = os.path.join(yaml_dest_dir, item)
                shutil.copy2(src, dest)
                files_deployed.append(f"config/application/{item}")

            elif os.path.isfile(src):
                # All other files (main.py, __init__.py, helpers, etc.) → apps/<app_name>/
                dest = os.path.join(app_dir, item)
                shutil.copy2(src, dest)
                files_deployed.append(f"apps/{app_name}/{item}")

            elif os.path.isdir(src):
                # Subdirectories → apps/<app_name>/<subdir>/
                dest = os.path.join(app_dir, item)
                shutil.copytree(src, dest)
                files_deployed.append(f"apps/{app_name}/{item}/")

    package_info = {
        "requested": True,
        "status": "pending",
        "binary_path": None,
        "manifest_path": None,
    }

    try:
        binary_path, manifest_path = package(app_name)
        if not os.path.exists(binary_path) or not os.path.exists(manifest_path):
            _cleanup_uploaded_app_artifacts(app_name)
            raise HTTPException(
                status_code=500,
                detail=(
                    f"App upload failed during packaging for '{app_name}'. "
                    "Built executable/manifest not found. Upload was rolled back."
                ),
            )

        package_info = {
            "requested": True,
            "status": "done",
            "binary_path": binary_path,
            "manifest_path": manifest_path,
        }
    except SystemExit as exc:
        _cleanup_uploaded_app_artifacts(app_name)
        raise HTTPException(
            status_code=500,
            detail=(
                f"App upload failed during packaging for '{app_name}'. "
                f"Packager exited with code: {exc.code}. Upload was rolled back."
            ),
        )

    master_api_url = _require_master_api_url()
    try:
        _http_post_json(
            f"{master_api_url}/apps/{app_name}/lifecycle/start",
            {},
            headers=_authorization_headers(_session.get("token")),
        )
    except HTTPException as exc:
        _cleanup_uploaded_app_artifacts(app_name)
        raise HTTPException(
            status_code=500,
            detail=(
                f"App upload failed while starting lifecycle for '{app_name}': {exc.detail}. "
                "Upload was rolled back."
            ),
        )

    return JSONResponse(
        status_code=201,
        content={
            "status": "success",
            "app_name": app_name,
            "message": f"App '{app_name}' uploaded and deployed successfully.",
            "files_deployed": files_deployed,
            "runtime_env_keys": resolve_app_runtime_env_keys(app_name),
            "packaging": package_info,
        },
    )


class RunAppRequest(BaseModel):
    app_name: str
    input: str
    agent: str | None = None
    entry_point: str | None = None
    timeout_s: int = 45


class SubmitAppRequest(BaseModel):
    app_name: str
    input: str
    agent: str | None = None
    entry_point: str | None = None
    timeout_s: int = 60


@app.post("/submit-app")
async def submit_app(request: SubmitAppRequest, session: dict = Depends(_require_upload_auth)):
    app_name = request.app_name.strip().lower()
    if not app_name:
        raise HTTPException(status_code=400, detail="app_name is required")

    if app_name not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_name}' not found")

    is_active, active_reason = _is_app_active(app_name, token=session.get("token"))
    if not is_active:
        raise HTTPException(
            status_code=409,
            detail=(
                f"App '{app_name}' is inactive and cannot accept tasks. "
                f"Reason: {active_reason}. Start app lifecycle first."
            ),
        )

    cfg = _read_app_config_safe(app_name)
    app_cfg = cfg.get("app", cfg)
    agent = request.agent or app_cfg.get("default_agent", "planner")
    entry_point = request.entry_point or app_cfg.get("entry_point", "main:app")

    submit_payload = {
        "app_id": app_name,
        "entry_point": entry_point,
        "agent": agent,
        "input": request.input,
    }

    master_api_url = _require_master_api_url()

    submit_res = _http_post_json(
        f"{master_api_url}/submit",
        submit_payload,
        headers=_authorization_headers(session.get("token")),
    )
    task_id = submit_res.get("task_id")
    if not task_id:
        raise HTTPException(status_code=502, detail="Master submit did not return task_id")

    deadline = time.time() + max(1, request.timeout_s)
    while time.time() < deadline:
        result = _http_get_json(
            f"{master_api_url}/result/{task_id}",
            headers=_authorization_headers(session.get("token")),
        )
        if result.get("status") != "pending or not found":
            return {
                "status": "done",
                "task_id": task_id,
                "app_name": app_name,
                "agent": agent,
                "entry_point": entry_point,
                "result": result,
            }
        time.sleep(0.5)

    return {
        "status": "timeout",
        "task_id": task_id,
        "app_name": app_name,
        "agent": agent,
        "entry_point": entry_point,
        "detail": "Task submitted, but timed out waiting for result.",
    }


@app.post("/run-app")
async def run_app(request: RunAppRequest, session: dict = Depends(_require_upload_auth)):
    app_name = request.app_name.strip().lower()
    if not app_name:
        raise HTTPException(status_code=400, detail="app_name is required")

    if app_name not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_name}' not found")

    is_active, active_reason = _is_app_active(app_name, token=session.get("token"))
    if not is_active:
        raise HTTPException(
            status_code=409,
            detail=(
                f"App '{app_name}' is inactive and cannot accept tasks. "
                f"Reason: {active_reason}. Start app lifecycle first."
            ),
        )

    cfg = _read_app_config_safe(app_name)
    app_cfg = cfg.get("app", cfg)
    agent = request.agent or app_cfg.get("default_agent", "planner")
    entry_point = request.entry_point or app_cfg.get("entry_point", "main:app")

    submit_payload = {
        "app_id": app_name,
        "entry_point": entry_point,
        "agent": agent,
        "input": request.input,
    }

    master_api_url = _require_master_api_url()

    submit_res = _http_post_json(
        f"{master_api_url}/submit",
        submit_payload,
        headers=_authorization_headers(session.get("token")),
    )
    task_id = submit_res.get("task_id")
    if not task_id:
        raise HTTPException(status_code=502, detail="Master submit did not return task_id")

    deadline = time.time() + max(1, request.timeout_s)
    while time.time() < deadline:
        result = _http_get_json(
            f"{master_api_url}/result/{task_id}",
            headers=_authorization_headers(session.get("token")),
        )
        if result.get("status") != "pending or not found":
            return {
                "task_id": task_id,
                "app_name": app_name,
                "agent": agent,
                "result": result,
            }
        time.sleep(0.5)

    return {
        "task_id": task_id,
        "app_name": app_name,
        "agent": agent,
        "status": "timeout",
        "detail": "Task submitted, but timed out waiting for result.",
    }


@app.get("/task-result/{task_id}")
async def task_result(task_id: str, session: dict = Depends(_require_upload_auth)):
    task_id = task_id.strip()
    if not task_id:
        raise HTTPException(status_code=400, detail="task_id is required")

    master_api_url = _require_master_api_url()

    result = _http_get_json(
        f"{master_api_url}/result/{task_id}",
        headers=_authorization_headers(session.get("token")),
    )
    return {
        "task_id": task_id,
        "result": result,
    }


@app.get("/apps/{app_id}/lifecycle")
async def get_app_lifecycle(app_id: str, session: dict = Depends(_require_upload_auth)):
    app_id = app_id.strip().lower()
    if not app_id:
        raise HTTPException(status_code=400, detail="app_id is required")

    if app_id not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    master_api_url = _require_master_api_url()

    result = _http_get_json(
        f"{master_api_url}/apps/{app_id}/lifecycle",
        headers=_authorization_headers(session.get("token")),
    )
    return result


@app.post("/apps/{app_id}/lifecycle/start")
async def start_app_lifecycle(app_id: str, session: dict = Depends(_require_upload_auth)):
    app_id = app_id.strip().lower()
    if not app_id:
        raise HTTPException(status_code=400, detail="app_id is required")

    if app_id not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    master_api_url = _require_master_api_url()

    result = _http_post_json(
        f"{master_api_url}/apps/{app_id}/lifecycle/start",
        {},
        headers=_authorization_headers(session.get("token")),
    )
    with _app_manual_status_lock:
        _app_manual_status[app_id] = True
    return result


@app.post("/apps/{app_id}/lifecycle/stop")
async def stop_app_lifecycle(app_id: str, session: dict = Depends(_require_upload_auth)):
    app_id = app_id.strip().lower()
    if not app_id:
        raise HTTPException(status_code=400, detail="app_id is required")

    if app_id not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    master_api_url = _require_master_api_url()

    result = _http_post_json(
        f"{master_api_url}/apps/{app_id}/lifecycle/stop",
        {},
        headers=_authorization_headers(session.get("token")),
    )
    with _app_manual_status_lock:
        _app_manual_status[app_id] = False
    return result


@app.post("/apps/{app_id}/status")
async def set_app_status(app_id: str, request: AppStatusRequest, _session: dict = Depends(_require_upload_auth)):
    app_id = app_id.strip().lower()
    if not app_id:
        raise HTTPException(status_code=400, detail="app_id is required")

    if app_id not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    with _app_manual_status_lock:
        _app_manual_status[app_id] = bool(request.active)

    return {
        "app_id": app_id,
        "active": bool(request.active),
    }


# ── Helpers ───────────────────────────────────

def _find_app_root(tmpdir: str, app_name: str) -> str:
    """
    Locate the directory inside the unzipped tmpdir that contains main.py.
    Handles two zip layouts:
      - Flat:   main.py  __init__.py  app_name.yaml   (all at zip root)
      - Nested: app_name/main.py  app_name/__init__.py  app_name/app_name.yaml
    """
    # Flat layout
    if os.path.exists(os.path.join(tmpdir, "main.py")):
        return tmpdir

    # Robust nested layout discovery.
    # We score candidate folders to prefer those that look like a full app root,
    # while keeping behavior stable for current flat/one-level zips.
    best_candidate = ""
    best_score = -1
    best_depth = 10**9

    for root, _dirs, files in os.walk(tmpdir):
        if "main.py" not in files:
            continue

        score = 1
        if "__init__.py" in files:
            score += 1
        if f"{app_name}.yaml" in files:
            score += 3

        rel = os.path.relpath(root, tmpdir)
        depth = 0 if rel == "." else rel.count(os.sep) + 1

        if score > best_score or (score == best_score and depth < best_depth):
            best_candidate = root
            best_score = score
            best_depth = depth

    if best_candidate:
        return best_candidate

    # Fallback — validation will surface the missing files.
    return tmpdir


def _cleanup_uploaded_app_artifacts(app_name: str) -> None:
    app_dir = os.path.join(REPO_ROOT, "apps", app_name)
    config_yaml = os.path.join(REPO_ROOT, "config", "application", f"{app_name}.yaml")
    manifest_path = os.path.join(REPO_ROOT, "dist", f"{app_name}_manifest.json")
    binary_path = os.path.join(REPO_ROOT, "dist", f"{app_name}_app")
    binary_path_exe = binary_path + ".exe"

    try:
        if os.path.isdir(app_dir):
            shutil.rmtree(app_dir, ignore_errors=True)
    except Exception:
        pass

    for path in [config_yaml, manifest_path, binary_path, binary_path_exe]:
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass


def _list_app_names():
    apps_dir = os.path.join(REPO_ROOT, "apps")
    if not os.path.exists(apps_dir):
        return []

    return sorted(
        d for d in os.listdir(apps_dir)
        if os.path.isdir(os.path.join(apps_dir, d)) and not d.startswith("_")
    )


def _read_app_config_safe(app_name: str):
    try:
        return read_app_yaml(app_name) or {}
    except BaseException:
        return {}


def _resolve_executable_path(app_name: str):
    manifest_path = os.path.join(REPO_ROOT, "dist", f"{app_name}_manifest.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as mf:
                manifest = json.load(mf)
            path = manifest.get("binary_path")
            if path:
                # Handle both absolute and relative paths
                if not os.path.isabs(path):
                    path = os.path.join(REPO_ROOT, path)
                if os.path.exists(path):
                    return path
        except Exception:
            pass

    plain = os.path.join(REPO_ROOT, "dist", f"{app_name}_app")
    if os.path.exists(plain):
        return plain
    if os.path.exists(plain + ".exe"):
        return plain + ".exe"
    return None


def _running_worker_count(app_name: str, token: str | None = None) -> int:
    master_api_url = _resolve_master_api_url()
    if not master_api_url:
        return 0

    try:
        lifecycle = _http_get_json(
            f"{master_api_url}/apps/{app_name}/lifecycle",
            headers=_authorization_headers(token),
        )
    except Exception:
        return 0

    workers = lifecycle.get("workers", []) if isinstance(lifecycle, dict) else []
    return sum(
        1
        for worker in workers
        if isinstance(worker, dict) and worker.get("status") == "running"
    )


def _is_app_active(app_name: str, token: str | None = None) -> tuple[bool, str]:
    with _app_manual_status_lock:
        manually_active = _app_manual_status.get(app_name, True)

    if not manually_active:
        return False, "manually set to inactive"

    executable_path = _resolve_executable_path(app_name)
    if executable_path:
        return True, "packaged executable available"

    running_workers = _running_worker_count(app_name, token=token)
    if running_workers > 0:
        return True, f"{running_workers} worker(s) running"

    return False, "no executable and no running workers"


def _http_post_json(url: str, payload: dict, headers: dict | None = None):
    body = json.dumps(payload).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers=request_headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=exc.code, detail=f"Master error: {detail}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Master request failed: {exc}")


def _http_get_json(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, method="GET", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=exc.code, detail=f"Master error: {detail}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Master request failed: {exc}")


MASTER_API_URL_CANDIDATES = _build_master_url_candidates(MASTER_API_URL)


# ── CLI entrypoint ────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "system.scripts.upload_api:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
    )
