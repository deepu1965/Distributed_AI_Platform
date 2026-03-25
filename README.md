# Distributed Agent Platform — MVP

## Project structure

```
distributed-agent-platform/
├── sdk/
│   └── platform_sdk.py       ← TEAM 1
├── orchestrator/
│   └── master.py             ← TEAM 2
├── worker/
│   └── worker.py             ← TEAM 3 (you)
├── app/
│   ├── main.py               ← TEAM 5
│   └── app.yaml
├── infra/
│   └── docker-compose.yml    ← TEAM 4
├── scripts/
│   └── launch.py             ← auto-launcher
└── requirements.txt
```

---

## Who owns what

| Team | Members | File | Job |
|------|---------|------|-----|
| T1 | M1 + M2 | sdk/platform_sdk.py | @agent, @tool decorators |
| T2 | M3 + M4 | orchestrator/master.py | FastAPI + Kafka producer |
| T3 | M5 + M6 | worker/worker.py | Kafka consumer + executor |
| T4 | M7 + M8 | infra/docker-compose.yml | Kafka infra + debug support |
| T5 | M9 + M10 | app/main.py | Demo agents + integration |

---

## Setup

```bash
pip install -r requirements.txt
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

## Kafka topics

| Topic | Producer | Consumer |
|-------|----------|----------|
| tasks | master.py | worker.py |
| results | worker.py | master.py |

### Task message
```json
{
  "task_id": "uuid",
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
