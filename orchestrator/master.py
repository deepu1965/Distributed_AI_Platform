# orchestrator/master.py
# TEAM 2 OWNS THIS FILE
# ─────────────────────────────────────────────
# Run:  python orchestrator/master.py
# ─────────────────────────────────────────────

import json
import uuid
import time
import threading
from kafka import KafkaProducer, KafkaConsumer

KAFKA_BROKER  = "localhost:9092"
TASK_TOPIC    = "tasks"
RESULT_TOPIC  = "results"

# ── In-memory result store ───────────────────
# Maps task_id → result (populated by result listener thread)
_results = {}
_results_lock = threading.Lock()

# ── Kafka clients ────────────────────────────

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    value_serializer=lambda v: json.dumps(v).encode("utf-8")
)

result_consumer = KafkaConsumer(
    RESULT_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id="orchestrator-group"
)

# ── Background result listener ───────────────

def _listen_for_results():
    """Runs in background thread — stores results as they arrive."""
    print("[Master] Listening for results...")
    for message in result_consumer:
        result = message.value
        task_id = result.get("task_id")
        with _results_lock:
            _results[task_id] = result
        print(f"[Master] Result received for task {task_id[:8]}...")

listener_thread = threading.Thread(target=_listen_for_results, daemon=True)
listener_thread.start()

# ── Public API ───────────────────────────────

def send_task(agent_name, input_data):
    """Send a task to the tasks topic. Returns task_id."""
    task_id = str(uuid.uuid4())
    task = {
        "task_id":    task_id,
        "agent":      agent_name,
        "input":      input_data,
        "timestamp":  time.time()
    }
    producer.send(TASK_TOPIC, task)
    producer.flush()
    print(f"[Master] Task sent → agent='{agent_name}' task_id={task_id[:8]}...")
    return task_id

def wait_for_result(task_id, timeout=30):
    """Block until result arrives or timeout (seconds)."""
    start = time.time()
    while time.time() - start < timeout:
        with _results_lock:
            if task_id in _results:
                return _results.pop(task_id)
        time.sleep(0.2)
    return {"task_id": task_id, "output": "ERROR: timeout waiting for result"}

# ── Demo entrypoint ──────────────────────────

if __name__ == "__main__":
    print("=" * 50)
    print("  Distributed Agent Platform — Master Node")
    print("=" * 50)

    # Demo: send 3 tasks to different agents
    tasks = [
        ("planner",    "AI agents in healthcare"),
        ("researcher", "Kafka distributed systems"),
        ("responder",  "Hello from master node"),
    ]

    task_ids = []
    for agent, input_data in tasks:
        tid = send_task(agent, input_data)
        task_ids.append((tid, agent))

    print(f"\n[Master] Waiting for {len(task_ids)} results...\n")

    for task_id, agent in task_ids:
        result = wait_for_result(task_id)
        print(f"\n{'─'*40}")
        print(f"  Agent   : {agent}")
        print(f"  Task ID : {task_id[:8]}...")
        print(f"  Output  : {result.get('output', 'N/A')}")
        print(f"  Worker  : {result.get('worker_id', 'unknown')}")

    print(f"\n{'='*50}")
    print("  All tasks complete.")
    print(f"{'='*50}")
