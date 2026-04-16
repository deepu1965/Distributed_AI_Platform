# Dockerized Runtime Guide

This guide explains how the full platform runs in containers and which runtime variables control behavior.

## 1. What Is Dockerized

The Compose stack in `infra/docker-compose.yml` runs:

- `zookeeper` + `kafka`
- `master` (orchestration engine on port `8000`)
- `worker_1`, `worker_2`, `worker_3` (distributed executors)
- `upload_api` (optional profile `upload-ui`; usually run locally via uvicorn)

All application teams (`app1`, `app2`, `app3`, `ex`) are baked into the same runtime image. Workers can execute any app requested through `/submit`.

`master`, `worker_*`, and `upload_api` mount the same workspace (`..:/app`).
This is required so uploaded ZIP apps and generated binaries in `dist/` are visible across all runtime services.

## 2. Runtime Variables Matrix

### Cross-platform variables

- `KAFKA_BROKER`
  - Used by: `system/orchestrator/master.py`, `system/worker/worker.py`, `system/sdk/kafka_app_runtime.py`
  - Purpose: Kafka bootstrap server
  - Example in Docker: `kafka:9092`

- `TASK_TOPIC`
  - Used by: `system/runtime/deployment.py` (resolved for orchestrator/worker)
  - Purpose: task topic override
  - Default: `tasks`

- `RESULT_TOPIC`
  - Used by: `system/runtime/deployment.py` (resolved for orchestrator/worker)
  - Purpose: result topic override
  - Default: `results`

- `WORKER_GROUP`
  - Used by: `system/runtime/deployment.py` (resolved for workers)
  - Purpose: Kafka consumer group for workers
  - Default: `worker-group`

- `ORCHESTRATOR_GROUP`
  - Used by: `system/runtime/deployment.py` (resolved for orchestrator listener)
  - Purpose: Kafka consumer group for orchestrator result listener
  - Default: `orchestrator-group`

- `GEMINI_API_KEY` (optional global fallback)
  - Used by: app model wrappers if app-specific config does not override it.
  - Purpose: Enables Gemini calls; if missing, apps use fallback text responses.

- `GEMINI_MODEL` (optional global fallback)
  - Used by: app model wrappers if app-specific config does not override it.
  - Purpose: model name override for agent generation

### Platform runtime override variables

- `DEFAULT_ENTRY_POINT`
  - Used by: `system/runtime/deployment.py`
  - Purpose: fallback entry point override

- `DEFAULT_MODEL`
  - Used by: `system/runtime/deployment.py`
  - Purpose: platform default model override

- `LOGICAL_INSTANCES`
  - Used by: `system/runtime/deployment.py`
  - Purpose: fallback logical instance count override

- `PHYSICAL_INSTANCES_PER_LOGICAL`
  - Used by: `system/runtime/deployment.py`
  - Purpose: fallback physical instance count per logical instance

- `TASK_TIMEOUT_S`
  - Used by: `system/runtime/deployment.py`
  - Purpose: task timeout override

- `WORKER_STARTUP_DELAY_S`
  - Used by: `system/runtime/deployment.py`
  - Purpose: worker startup stagger delay override

### Orchestration/UI variables

- `MASTER_API_URL`
  - Used by: `system/scripts/upload_api.py`
  - Purpose: Upload API target for submit/result calls (inside Docker this is `http://master:8000`)

### Task-scoped runtime variables (injected by worker to app process)

- `LOGICAL_INSTANCE_ID`
  - Source: task payload from orchestrator
  - Used by: `system/sdk/kafka_app_runtime.py`

- `PHYSICAL_INSTANCE_ID`
  - Source: task payload from orchestrator
  - Used by: `system/sdk/kafka_app_runtime.py`

- `TASK_ID`
  - Source: task payload from orchestrator
  - Used by: `system/sdk/kafka_app_runtime.py`

### App-scoped runtime variables (injected by worker from app config)

Workers now auto-read each app configuration and export app-specific variables into the
executed process environment. This enables UI-only runs without manual shell exports.

Source file:

- `config/application/<app_id>.yaml`

Supported config formats:

```yaml
app:
  runtime_env:
    GEMINI_API_KEY: "..."
    GEMINI_MODEL: "gemini-2.5-flash-lite"

  api_keys:
    gemini: "..."   # maps to GEMINI_API_KEY
    openai: "..."   # maps to OPENAI_API_KEY

  # backward compatible aliases
  gemini_api_key: "..."
  gemini_api_key_env: "..."
  gemini_model: "gemini-2.5-flash-lite"
```

Notes:

- `runtime_env` values are passed as-is (by env var name).
- `api_keys` values are mapped to `<NAME>_API_KEY` unless already ending with `_API_KEY`.
- UI dashboard shows configured key names only, never secret values.

### Worker optional pinning variables

- `WORKER_LOGICAL_INSTANCE_ID`
  - Defined in: `system/worker/worker.py`
  - Current state: parsed but not actively used for filtering

- `WORKER_PHYSICAL_INSTANCE_ID`
  - Defined in: `system/worker/worker.py`
  - Current state: parsed but not actively used for filtering

## 3. Runtime Capabilities Check

### Enabled in Docker stack

- Distributed task routing through Kafka topics (`tasks`, `results`)
- Multi-worker execution across replicas (`worker_1..3`)
- Agent-to-agent/tool request-reply channels in app runtime topics
- Orchestration API exposure (`/submit`, `/result/{task_id}`)
- Upload API exposure (`/upload-app`, `/run-app`, `/apps/status`)

### Capability gaps to be aware of

- No persistent result store (results are in-memory and pop-on-read in orchestrator)
- No auth on master/upload endpoints in MVP
- `WORKER_LOGICAL_INSTANCE_ID` and `WORKER_PHYSICAL_INSTANCE_ID` are defined but not currently used for worker-side task filtering
- App toolsets are mostly local/mock (e.g., app3 `api_tool` is mock)

## 4. How To Run and Access (Docker)

From repository root:

```bash
docker compose -f infra/docker-compose.yml up --build -d zookeeper kafka master worker_1 worker_2 worker_3
```

Skip rebuild:

```bash
docker compose -f infra/docker-compose.yml up -d zookeeper kafka master worker_1 worker_2 worker_3
```

Run upload API locally:

```bash
export MASTER_API_URL="http://localhost:8000"
uvicorn system.scripts.upload_api:app --host 0.0.0.0 --port 8001 --reload
```

Check status:

```bash
docker compose -f infra/docker-compose.yml ps
```

### Access endpoints

- Master API: `http://localhost:8000`
- Upload API: `http://localhost:8001`
- Kafka external listener (optional local clients): `localhost:29092`

### Submit and fetch result

```bash
curl -X POST http://localhost:8000/submit \
  -H "Content-Type: application/json" \
  -d '{
    "app_id":"app1",
    "entry_point":"main:app",
    "agent":"research_brief_app",
    "input":"AI agents in healthcare"
  }'
```

```bash
curl http://localhost:8000/result/<task_id>
```

### Upload and run from UI

- Open `http://localhost:8001`
- Upload ZIP app from the UI
- Upload automatically triggers packaging
- Confirm configured API/runtime key names in the dashboard
- Submit task from the same UI and inspect response in-place

Stop stack:

```bash
docker compose -f infra/docker-compose.yml down
```
