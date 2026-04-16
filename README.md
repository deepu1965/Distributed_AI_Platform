# Distributed Agent Platform — MVP

[![Executable First Smoke](https://github.com/lokabhiramchintada/IAS_Hack2/actions/workflows/executable-first-smoke.yml/badge.svg)](https://github.com/lokabhiramchintada/IAS_Hack2/actions/workflows/executable-first-smoke.yml)

## Project structure

```
distributed-agent-platform/
├── system/
│   ├── sdk/
│   │   └── platform_sdk.py
│   ├── orchestrator/
│   │   └── master.py
│   ├── worker/
│   │   └── worker.py
│   └── scripts/
│       └── launch.py
├── config/
│   ├── platform/
│   │   ├── kafka.yaml
│   │   └── runtime.yaml
│   └── application/
│       ├── app1.yaml
│       └── app2.yaml
├── apps/
│   ├── app1/
│   │   └── main.py
│   └── app2/
│       └── main.py
├── sdk/                      ← compatibility shim
├── orchestrator/             ← compatibility shim
├── worker/                   ← compatibility shim
├── scripts/                  ← compatibility shim
├── infra/
│   └── docker-compose.yml
└── requirements.txt
```

---

## Who owns what

| Team | Members | File | Job |
|------|---------|------|-----|
| T1 | M1 + M2 | system/sdk/platform_sdk.py | @agent, @tool decorators |
| T2 | M3 + M4 | system/orchestrator/master.py | Kafka producer + task routing |
| T3 | M5 + M6 | system/worker/worker.py | Kafka consumer + dynamic app loader |
| T4 | M7 + M8 | infra/docker-compose.yml | Kafka infra + debug support |
| T5 | M9 + M10 | apps/app1/main.py, apps/app2/main.py | Sample agentic applications |

---

## Setup

### Fresh Clone (recommended)

For a new Linux laptop:

1. Clone this repository and enter it.
1. Run bootstrap with UI enabled:

```bash
bash system/scripts/bootstrap_linux.sh --with-upload-ui
```

1. Wait for the script to finish, then open `http://localhost:8001`.

If Docker group membership was newly added by bootstrap, log out/in once and run this fast re-start command:

```bash
bash system/scripts/bootstrap_linux.sh --skip-os-packages --skip-docker --skip-project-deps --skip-package-apps --with-upload-ui --no-build
```

This bootstrap script does all of the following:

- installs base OS packages (python, pip, build tools, curl, git)
- installs Docker + Docker Compose (if missing)
- creates virtual environment at `.venv` and installs requirements
- packages all apps into `dist/` executables
- starts platform stack (`zookeeper`, `kafka`, `master`, `worker_1`, `worker_2`, `worker_3`, `upload_api`)
- auto-recovers once from legacy docker-compose recreate errors by running `down --remove-orphans` and retrying `up`

Quick health check after bootstrap:

```bash
docker compose -f infra/docker-compose.yml ps
curl -sS http://localhost:8001/runtime/status
```

Useful flags:

```bash
# skip service startup
bash system/scripts/bootstrap_linux.sh --skip-platform-start

# skip packaging if you only want environment + services
bash system/scripts/bootstrap_linux.sh --skip-package-apps

# start services without rebuilding images
bash system/scripts/bootstrap_linux.sh --no-build
```

### CI status checks (required before merge)

All PRs should have these checks passing:

- `Executable First Smoke` (workflow in `.github/workflows/executable-first-smoke.yml`)
- repository default checks configured by maintainers

The `Executable First Smoke` workflow validates:

- worker executable-first behavior is preserved
- bootstrap script keeps required onboarding flags
- syntax checks for worker/bootstrap stay green

### Manual setup

```bash
pip install -r requirements.txt
```

Configure app-specific API/runtime variables in each app config file:

- `config/application/<app_id>.yaml`

### App Descriptor Validator 

What it is:

- A standalone schema checker for app descriptor YAML files.
- It validates required keys, app id format/consistency, and deployment logical instance rules.

When to use it:

- Before committing changes to `config/application/*.yaml`.
- In CI/pre-merge checks.
- Before packaging or demo runs to catch descriptor mistakes early.

How to use it:

```bash
# Validate one app descriptor
python -m system.validator.app_validator --app-id app1

# Validate all app descriptors
python -m system.validator.app_validator --all
```

Exit codes:

- `0` = validation passed
- `1` = one or more validation failures

Note:

- This validator is currently standalone (manual/CI use) and is not auto-invoked by upload runtime paths.

### Platform Bootstrap (Standalone)

Why:

- Brings up readiness checks in one command (Kafka, master, workers) before you run demos.
- Avoids common local host-vs-container Kafka listener issues by selecting a reachable broker.

When:

- When running the platform locally without the Linux bootstrap script.
- When you want a fast smoke-start for worker/master readiness checks.

How:

```bash
# Start platform checks + workers
python -m system.scripts.platform_bootstrap --workers 3

# Also validate/package a specific app before run
python -m system.scripts.platform_bootstrap --workers 3 --app-id app1
```

Supported config patterns (all optional):

```yaml
app:
  # Explicit env names
  runtime_env:
    GEMINI_API_KEY: "YOUR_GEMINI_API_KEY"
    GEMINI_MODEL: "gemini-2.5-flash-lite"

  # Provider shorthand (auto-mapped to *_API_KEY)
  api_keys:
    gemini: "YOUR_GEMINI_API_KEY"
    openai: "YOUR_OPENAI_API_KEY"

  # Backward compatible fields
  gemini_api_key: "YOUR_GEMINI_API_KEY"
  gemini_api_key_env: "YOUR_GEMINI_API_KEY"
  gemini_model: "gemini-2.5-flash-lite"
```

Workers automatically inject these values into app processes at run time.
No manual `export` is required for normal UI-based runs.

By default, workers run packaged executables from `dist/` first.
Python `main.py` fallback is disabled unless `ALLOW_MAIN_PY_FALLBACK=true` is set.

For Docker-based runs, copy `.env.example` to `.env` and set values there.

---

## Run (Dockerized full platform)

This starts Kafka, orchestrator, and 3 workers in Docker.
Use this path if you are not using bootstrap.

```bash
docker compose -f infra/docker-compose.yml up --build -d zookeeper kafka master worker_1 worker_2 worker_3
```

Fast alternatives:

```bash
# start without rebuild
docker compose -f infra/docker-compose.yml up -d zookeeper kafka master worker_1 worker_2 worker_3

# stop stack
docker compose -f infra/docker-compose.yml down
```

Start Upload API locally (only needed when `upload_api` is not started by bootstrap/compose profile):

```bash
export MASTER_API_URL="http://localhost:8000"
uvicorn system.scripts.upload_api:app --host 0.0.0.0 --port 8001 --reload
```

Check status:

```bash
docker compose -f infra/docker-compose.yml ps
```

Access points:

- Master Orchestrator API: `http://localhost:8000`
- Upload/UI API: `http://localhost:8001`
- Kafka host listener: `localhost:29092`

### Security and logging

Platform APIs now support token-based authentication.

- `POST /auth/login` on both master and upload API (upload API proxies to master)
- protected endpoints require `Authorization: Bearer <token>`

Default credentials (override with env vars in compose):

- username: `admin`
- password: `admin123`

Relevant environment variables:

- `PLATFORM_AUTH_ENABLED` (default: `true`)
- `PLATFORM_AUTH_USERNAME` (default: `admin`)
- `PLATFORM_AUTH_PASSWORD` (default: `admin123`)
- `PLATFORM_TOKEN_TTL_S` (default: `3600`)
- `LOG_LEVEL` (default: `INFO`)

Quick auth example:

```bash
TOKEN=$(curl -sS -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -sS http://localhost:8000/auth/validate -H "Authorization: Bearer ${TOKEN}"
```

Stop everything:

```bash
docker compose -f infra/docker-compose.yml down
```

Detailed runtime variable matrix and capability coverage:

- `docs/docker_runtime_guide.md`

### Upload ZIP, package, and run on demand

1. Open `http://localhost:8001`
1. In **Upload App ZIP** provide app name + zip file
1. Upload will automatically package the app
1. Click **Submit Task** to submit and get the result in the same panel

This works alongside Docker because `master` and `workers` share the same mounted project workspace.

---

## Run (manual — 4 terminals)

```bash
# Terminal 1 — Kafka
docker compose -f infra/docker-compose.yml up -d zookeeper kafka

# Terminal 2 — Worker 1
python system/worker/worker.py

# Terminal 3 — Worker 2
python system/worker/worker.py

# Terminal 4 — Master
python system/orchestrator/master.py
```

## Run (one command)

```bash
docker compose -f infra/docker-compose.yml up --build -d zookeeper kafka master worker_1 worker_2 worker_3
```

## Upload API first workflow (as requested)

Start with Docker (recommended):

```bash
docker compose -f infra/docker-compose.yml up --build -d zookeeper kafka master worker_1 worker_2 worker_3
```

Then start upload API locally:

```bash
export MASTER_API_URL="http://localhost:8000"
uvicorn system.scripts.upload_api:app --host 0.0.0.0 --port 8001 --reload
```

Then open `http://localhost:8001` and do:

1. **Upload App ZIP** -> upload your zip app
1. Packaging happens automatically after upload
1. **Submit Task** -> submits and returns result (or timeout with task id)

Equivalent API calls:

```bash
# Upload zip (packaging is automatic)
TOKEN=$(curl -sS -X POST http://localhost:8001/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')

curl -X POST http://localhost:8001/upload-app \
  -H "Authorization: Bearer ${TOKEN}" \
  -F "app_name=myapp" \
  -F "zip_file=@/path/to/myapp.zip"

# Submit task and wait for result
curl -X POST http://localhost:8001/submit-app \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"app_name":"myapp", "input":"hello", "timeout_s":60}'

# Stop docker stack when done
docker compose -f infra/docker-compose.yml down
```

---

## Test apps via curl (WSL/Linux)

Once master and workers are running, submit tasks to `/submit` and fetch output from `/result/{task_id}`.

```bash
TOKEN=$(curl -sS -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

### Submit app1 (research brief)

```bash
curl -X POST http://localhost:8000/submit \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "app_id":"app1",
    "entry_point":"main:app",
    "agent":"research_brief_app",
    "input":"AI agents in healthcare"
  }'
```

### Submit app2 (incident triage)

```bash
curl -X POST http://localhost:8000/submit \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "app_id":"app2",
    "entry_point":"main:app",
    "agent":"incident_triage_app",
    "input":"Checkout API is failing for 30% users in EU region"
  }'
```

Each submit response returns:

```json
{"task_id":"<uuid>","status":"submitted"}
```

Use the exact `task_id` from submit response:

```bash
curl -H "Authorization: Bearer ${TOKEN}" http://localhost:8000/result/<task_id>
```

If still running, poll until result appears:

```bash
while true; do
  R=$(curl -s -H "Authorization: Bearer ${TOKEN}" http://localhost:8000/result/<task_id>)
  echo "$R"
  echo "$R" | grep -q '"status":"pending or not found"' || break
  sleep 1
done
```

Notes:
- The task ID must match exactly (including first character).
- `/result/{task_id}` is pop-on-read in this MVP, so a second read for the same ID can return `pending or not found`.

---

## Sample Agentic AI Applications

The app layer now contains two sample multi-step agentic applications:

1. `research_brief_app`
  - Flow: planner -> evidence collector -> critic -> final writer
  - Good for: research synthesis and action-oriented brief generation

2. `incident_triage_app`
  - Flow: severity classifier -> runbook mapper -> response drafter
  - Good for: incident handling and customer/internal comms drafts

Both run on Gemini 2.5 Flash-Lite when API key/model values are configured in
`config/application/<app_id>.yaml` and auto-injected by workers.
Without a key, they run in safe fallback mode so platform orchestration still works.

---
---

## Team 2: Orchestrator & Packager (Detailed Guide)

Team 2 is responsible for the **FastAPI Orchestrator Layer** and the **Application Packager**. 

### 1. Orchestrator API (`system/orchestrator/master.py`)
The Orchestrator acts as the "brain" and the active REST API gateway of the platform. Instead of blocking operations locally, it interacts with worker nodes asynchronously via Kafka.
* **POST `/auth/login`**: Authenticates platform users and returns a bearer token.
* **GET `/auth/validate`**: Validates bearer tokens for API clients.
* **POST `/submit`**: Accepts a JSON payload containing the task instructions (`app_id`, `entry_point`, `agent`, `input`). Internally generates a `task_id` and publishes the request via a `KafkaProducer` to the `tasks` topic.
* **Background Listener**: A daemonized consumer reads continuously from the `results` topic to capture finished outputs and store them in an in-memory state dictionary (`_results`).
* **GET `/result/{task_id}`**: Fast endpoint that queries the `_results` dictionary, either popping the final result if complete, or returning `status: "pending"` otherwise.

**Master health endpoint (`/health`)**

- **Why**: quick readiness signal for master + Kafka connectivity.
- **When**: after startup, before sending tasks, or while debugging pending tasks.
- **How**:

```bash
curl http://localhost:8000/health
```

Look at `status`, `kafka_connected`, `uptime_s`, and `pending_results`.

`/submit` and `/result/{task_id}` are token-protected when `PLATFORM_AUTH_ENABLED=true`.

**How to run standalone:**
```bash
uvicorn system.orchestrator.master:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Application Packager (`system/packager/packager.py`)
Because our agent apps are structured loosely, the packager bundles an application context into an isolated deployable zip archive, combined with its necessary manifest configurations.
* **Usage**: Point it at an `app_id`. It dynamically reads `config/application/<app_id>.yaml`.
* **Output**: Writes `dist/<app_id>_bundle.zip` containing the app code and `dist/<app_id>_manifest.json` containing standardized execution metadata (`name`, `entry_point`, `runtime`).

**How to package an app:**
```bash
python system/packager/packager.py --app-id app1
```

---
## Kafka topics

| Topic | Producer | Consumer |
|-------|----------|----------|
| tasks | master.py | worker.py |
| results | worker.py | master.py |

Partition defaults (configurable in compose env):

- `TASK_TOPIC_PARTITIONS=6`
- `RESULT_TOPIC_PARTITIONS=3`

Master performs partition-aware routing to align logical/physical instance targeting with Kafka partitions.

### Application runtime Kafka channels

Each application task now creates scoped channels for intra-app communication:

- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.orchestrator.agent.req`
- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.orchestrator.agent.res`
- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.orchestrator.tool.req`
- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.orchestrator.tool.res`
- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.agent.tool.req`
- `app.<app_id>.li.<logical_instance_id>.pi.<physical_instance_id>.task.<task_id>.agent.tool.res`

This enables Kafka-based communication for:

- orchestration -> agents
- orchestration -> tools
- agents -> tools

---

## Deployment topology model

The Hackathon 2 runtime/application model now supports topology-aware deployment:

- Multiple logical instances per app.
- Multiple physical instances per logical instance.

Model fields:

- `config/platform/runtime.yaml`
  - `runtime.deployment.logical_instances`
  - `runtime.deployment.physical_instances_per_logical`
  - `runtime.deployment.task_timeout_s`
  - `runtime.deployment.worker_startup_delay_s`
- `config/application/<app>.yaml`
  - `app.deployment.logical_instances[]`
  - `id`
  - `default_agent`
  - `physical_instances`

Task messages now carry:

- `logical_instance_id`
- `physical_instance_count`
- `target_physical_instance`
- `partition`
- `route_key`

### Task message
```json
{
  "task_id": "uuid",
  "app_id": "app1",
  "entry_point": "main:app",
  "agent": "planner",
  "input": "AI agents in healthcare"
}
```

### Result message
```json
{
  "task_id": "uuid",
  "output": "Plan for...",
  "worker_id": "worker-A12F3",
  "elapsed_s": 0.003,
  "status": "done"
}
```

---

## Judge pitch

> "We built a distributed agent execution platform.
> Developers define agents using our SDK.
> The master node routes tasks via Kafka with token-protected APIs.
> Multiple worker nodes execute agents independently and return results.
> Partition-aware routing improves load spread and scaling behavior across workers.
> scaling is just running another `python worker.py`."

---

## Demo checklist

- [ ] Kafka running (`docker ps`)
- [ ] 3 worker terminals open, all showing "Listening..."
- [ ] Run master, show tasks distributing across workers
- [ ] Point at different worker IDs in the output
- [ ] Say: "each of these could be a different machine"
