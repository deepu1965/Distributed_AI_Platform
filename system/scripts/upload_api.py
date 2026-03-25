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
#   POST /upload-app    → validates and deploys a zipped app (+ optional packaging)
#   POST /run-app       → submit task to master and return result
# ─────────────────────────────────────────────

import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from system.packager.packager import package, read_app_yaml

REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
MASTER_API_URL = os.environ.get("MASTER_API_URL", "http://localhost:8000").rstrip("/")

app = FastAPI(title="Distributed Agent Platform — App Uploader")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Serve UI ─────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def serve_ui():
    html_path = os.path.join(os.path.dirname(__file__), "upload.html")
    with open(html_path, "r") as f:
        return f.read()


# ── List existing apps ────────────────────────

@app.get("/apps")
async def list_apps():
    apps = _list_app_names()
    return {"apps": apps}


@app.get("/apps/status")
async def apps_status():
    app_rows = []
    for app_name in _list_app_names():
        cfg = _read_app_config_safe(app_name)
        app_cfg = cfg.get("app", cfg)
        executable_path = _resolve_executable_path(app_name)

        app_rows.append(
            {
                "app_name": app_name,
                "default_agent": app_cfg.get("default_agent", "planner"),
                "entry_point": app_cfg.get("entry_point", "main:app"),
                "packaged": bool(executable_path),
                "active": bool(executable_path),
                "executable_path": executable_path,
            }
        )

    active_count = sum(1 for row in app_rows if row["active"])
    return {
        "apps": app_rows,
        "active_count": active_count,
        "total_count": len(app_rows),
        "master_api_url": MASTER_API_URL,
    }


# ── Upload endpoint ────────────────────────────

@app.post("/upload-app")
async def upload_app(
    app_name: str = Form(...),
    zip_file: UploadFile = File(...),
    package_executable: bool = Form(False),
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
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Missing required file(s): {', '.join(missing)}. "
                    f"Your zip must contain: main.py, __init__.py, {app_name}.yaml"
                ),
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
        "requested": package_executable,
        "status": "skipped",
        "binary_path": None,
        "manifest_path": None,
    }

    if package_executable:
        try:
            binary_path, manifest_path = package(app_name)
            package_info = {
                "requested": True,
                "status": "done",
                "binary_path": binary_path,
                "manifest_path": manifest_path,
            }
        except SystemExit as exc:
            raise HTTPException(
                status_code=500,
                detail=(
                    f"App uploaded, but packaging failed for '{app_name}'. "
                    f"Packager exited with code: {exc.code}"
                ),
            )

    return JSONResponse(
        status_code=201,
        content={
            "status": "success",
            "app_name": app_name,
            "message": f"App '{app_name}' uploaded and deployed successfully.",
            "files_deployed": files_deployed,
            "packaging": package_info,
        },
    )


class RunAppRequest(BaseModel):
    app_name: str
    input: str
    agent: str | None = None
    entry_point: str | None = None
    timeout_s: int = 45


@app.post("/run-app")
async def run_app(request: RunAppRequest):
    app_name = request.app_name.strip().lower()
    if not app_name:
        raise HTTPException(status_code=400, detail="app_name is required")

    if app_name not in _list_app_names():
        raise HTTPException(status_code=404, detail=f"App '{app_name}' not found")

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

    submit_res = _http_post_json(f"{MASTER_API_URL}/submit", submit_payload)
    task_id = submit_res.get("task_id")
    if not task_id:
        raise HTTPException(status_code=502, detail="Master submit did not return task_id")

    deadline = time.time() + max(1, request.timeout_s)
    while time.time() < deadline:
        result = _http_get_json(f"{MASTER_API_URL}/result/{task_id}")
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

    # Nested layout — one level deep
    for entry in os.listdir(tmpdir):
        candidate = os.path.join(tmpdir, entry)
        if os.path.isdir(candidate) and os.path.exists(os.path.join(candidate, "main.py")):
            return candidate

    # Fallback — validation will surface the missing files
    return tmpdir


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
    except Exception:
        return {}


def _resolve_executable_path(app_name: str):
    manifest_path = os.path.join(REPO_ROOT, "dist", f"{app_name}_manifest.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as mf:
                manifest = json.load(mf)
            path = manifest.get("binary_path")
            if path and os.path.exists(path):
                return path
        except Exception:
            pass

    plain = os.path.join(REPO_ROOT, "dist", f"{app_name}_app")
    if os.path.exists(plain):
        return plain
    if os.path.exists(plain + ".exe"):
        return plain + ".exe"
    return None


def _http_post_json(url: str, payload: dict):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=exc.code, detail=f"Master error: {detail}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Master request failed: {exc}")


def _http_get_json(url: str):
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=exc.code, detail=f"Master error: {detail}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Master request failed: {exc}")


# ── CLI entrypoint ────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "system.scripts.upload_api:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
    )
