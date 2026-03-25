# worker/worker.py
# TEAM 3 OWNS THIS FILE  ← YOUR FILE
# ─────────────────────────────────────────────
# Run:  python worker/worker.py
# Run 3 workers: open 3 terminals, run same cmd
# Kafka round-robins tasks across all workers.
# ─────────────────────────────────────────────

import json
import sys
import os
import uuid
import time

# Make sure app + sdk are importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kafka import KafkaConsumer, KafkaProducer

KAFKA_BROKER  = "localhost:9092"
TASK_TOPIC    = "tasks"
RESULT_TOPIC  = "results"

# Unique ID for THIS worker instance — shows up in logs + results
WORKER_ID = "worker-" + str(uuid.uuid4())[:5].upper()

# ── Import the app (SDK agents live here) ────
# Team 3 imports the app Team 5 builds.
# As long as app/main.py exists, this works.
try:
    from app.main import app
    print(f"[{WORKER_ID}] App loaded. Agents: {app.list_agents()}")
except ImportError as e:
    print(f"[{WORKER_ID}] WARNING: Could not import app — {e}")
    print(f"[{WORKER_ID}] Running in fallback mode (echo only)")
    app = None

# ── Kafka clients ────────────────────────────

consumer = KafkaConsumer(
    TASK_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id="worker-group"   # ← same group = Kafka load-balances across workers
)

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    value_serializer=lambda v: json.dumps(v).encode("utf-8")
)

# ── Execution ────────────────────────────────

def execute_task(task):
    """Look up agent by name and call .run(input). Returns output string."""
    agent_name = task.get("agent", "planner")
    input_data = task.get("input", "")

    if app is None:
        return f"[Fallback] Echo: {input_data}"

    agent = app.get_agent(agent_name)

    if agent:
        try:
            return agent.run(input_data)
        except Exception as e:
            return f"ERROR during agent execution: {e}"
    else:
        return f"ERROR: agent '{agent_name}' not registered. Available: {app.list_agents()}"

# ── Main loop ────────────────────────────────

print("=" * 50)
print(f"  Worker Node: {WORKER_ID}")
print(f"  Listening on topic: '{TASK_TOPIC}'")
print("=" * 50)

for message in consumer:
    task = message.value
    task_id = task.get("task_id", "unknown")

    print(f"\n[{WORKER_ID}] Task received: {task_id[:8]}... agent='{task.get('agent')}'")

    start = time.time()
    output = execute_task(task)
    elapsed = round(time.time() - start, 3)

    result = {
        "task_id":   task_id,
        "output":    output,
        "worker_id": WORKER_ID,
        "elapsed_s": elapsed,
        "status":    "done"
    }

    producer.send(RESULT_TOPIC, result)
    producer.flush()

    print(f"[{WORKER_ID}] Result sent  : {task_id[:8]}... ({elapsed}s)")
    print(f"[{WORKER_ID}] Output       : {str(output)[:100]}")
