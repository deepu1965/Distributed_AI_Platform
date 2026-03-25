import json
import threading
import time
import uuid

from kafka import KafkaConsumer, KafkaProducer

KAFKA_BROKER = "localhost:9092"
TASK_TOPIC = "tasks"
RESULT_TOPIC = "results"

_results = {}
_results_lock = threading.Lock()

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
)

result_consumer = KafkaConsumer(
    RESULT_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id="orchestrator-group",
)


def _listen_for_results():
    print("[Master] Listening for results...")
    for message in result_consumer:
        result = message.value
        task_id = result.get("task_id")
        with _results_lock:
            _results[task_id] = result
        print(f"[Master] Result received for task {task_id[:8]}...")


def send_task(app_id, entry_point, agent_name, input_data):
    """Send a task to the tasks topic with dynamic app routing fields."""
    task_id = str(uuid.uuid4())
    task = {
        "task_id": task_id,
        "app_id": app_id,
        "entry_point": entry_point,
        "agent": agent_name,
        "input": input_data,
        "timestamp": time.time(),
    }
    producer.send(TASK_TOPIC, task)
    producer.flush()
    print(
        f"[Master] Task sent -> app='{app_id}' entry='{entry_point}' "
        f"agent='{agent_name}' task_id={task_id[:8]}..."
    )
    return task_id


def wait_for_result(task_id, timeout=30):
    start = time.time()
    while time.time() - start < timeout:
        with _results_lock:
            if task_id in _results:
                return _results.pop(task_id)
        time.sleep(0.2)
    return {"task_id": task_id, "output": "ERROR: timeout waiting for result"}


def main():
    listener_thread = threading.Thread(target=_listen_for_results, daemon=True)
    listener_thread.start()

    print("=" * 50)
    print("  Distributed Agent Platform - Master Node")
    print("=" * 50)

    tasks = [
        (
            "app1",
            "main:app",
            "research_brief_app",
            "Build a practical research brief on AI agents in healthcare compliance",
        ),
        (
            "app2",
            "main:app",
            "incident_triage_app",
            "Payments API latency has tripled and 20% of checkouts are failing",
        ),
    ]

    task_ids = []
    for app_id, entry_point, agent, input_data in tasks:
        tid = send_task(app_id, entry_point, agent, input_data)
        task_ids.append((tid, app_id, agent))

    print(f"\n[Master] Waiting for {len(task_ids)} results...\n")

    for task_id, app_id, agent in task_ids:
        result = wait_for_result(task_id)
        print(f"\n{'-' * 40}")
        print(f"  App     : {app_id}")
        print(f"  Agent   : {agent}")
        print(f"  Task ID : {task_id[:8]}...")
        print(f"  Output  : {result.get('output', 'N/A')}")
        print(f"  Worker  : {result.get('worker_id', 'unknown')}")

    print(f"\n{'=' * 50}")
    print("  All tasks complete.")
    print(f"{'=' * 50}")


if __name__ == "__main__":
    main()
