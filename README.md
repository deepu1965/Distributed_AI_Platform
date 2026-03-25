# Distributed Agent Platform — MVP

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

```bash
pip install -r requirements.txt
```

Set your Gemini API key (you can provide this at runtime):

Windows PowerShell:
```powershell
$env:GEMINI_API_KEY="YOUR_API_KEY"
```

Optional model override (default is Gemini 2.5 Flash-Lite):

```powershell
$env:GEMINI_MODEL="gemini-2.5-flash-lite"
```

---

## Run (manual — 4 terminals)

```bash
# Terminal 1 — Kafka
docker compose -f infra/docker-compose.yml up -d

# Terminal 2 — Worker 1
python worker/worker.py

# Terminal 3 — Worker 2
python worker/worker.py

# Terminal 4 — Master
python orchestrator/master.py
```

## Run (one command)

```bash
python scripts/launch.py
```

---

## Sample Agentic AI Applications

The app layer now contains two sample multi-step agentic applications:

1. `research_brief_app`
  - Flow: planner -> evidence collector -> critic -> final writer
  - Good for: research synthesis and action-oriented brief generation

2. `incident_triage_app`
  - Flow: severity classifier -> runbook mapper -> response drafter
  - Good for: incident handling and customer/internal comms drafts

Both run on Gemini 2.5 Flash-Lite when `GEMINI_API_KEY` is set.
Without a key, they run in safe fallback mode so platform orchestration still works.

---
---

## Team 2: Orchestrator & Packager (Detailed Guide)

Team 2 is responsible for the **FastAPI Orchestrator Layer** and the **Application Packager**. 

### 1. Orchestrator API (`system/orchestrator/master.py`)
The Orchestrator acts as the "brain" and the active REST API gateway of the platform. Instead of blocking operations locally, it interacts with worker nodes asynchronously via Kafka.
* **POST `/submit`**: Accepts a JSON payload containing the task instructions (`app_id`, `entry_point`, `agent`, `input`). Internally generates a `task_id` and publishes the request via a `KafkaProducer` to the `tasks` topic.
* **Background Listener**: A daemonized consumer reads continuously from the `results` topic to capture finished outputs and store them in an in-memory state dictionary (`_results`).
* **GET `/result/{task_id}`**: Fast endpoint that queries the `_results` dictionary, either popping the final result if complete, or returning `status: "pending"` otherwise.

**How to run standalone:**
```bash
uvicorn system.orchestrator.master:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Application Packager (`system/packager/packager.py`)
Because our agent apps shouldn't rely on the host having a specific Python environment, the packager builds standalone binary executables of the applications!
* **Usage**: Point it at an `app_id`. It dynamically reads `config/application/<app_id>.yaml` and installs requirements.
* **Output**: Uses PyInstaller to write a fully compiled standalone binary `dist/<app_id>_app` containing the Python interpreter and the app code, plus a `dist/<app_id>_manifest.json` containing standardized execution metadata.

**How to package an app:**
```bash
python system/packager/packager.py --app-id app1
```

---

---
## Kafka topics

| Topic | Producer | Consumer |
|-------|----------|----------|
| tasks | master.py | worker.py |
| results | worker.py | master.py |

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
> The master node routes tasks via Kafka.
> Multiple worker nodes execute agents independently and return results.
> Kafka automatically load-balances tasks across workers —
> scaling is just running another `python worker.py`."

---

## Demo checklist

- [ ] Kafka running (`docker ps`)
- [ ] 3 worker terminals open, all showing "Listening..."
- [ ] Run master, show tasks distributing across workers
- [ ] Point at different worker IDs in the output
- [ ] Say: "each of these could be a different machine"
