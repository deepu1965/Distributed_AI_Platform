import json
import os
import subprocess
import time
import uuid

from kafka import KafkaConsumer, KafkaProducer

KAFKA_BROKER = "localhost:9092"
TASK_TOPIC = "tasks"
RESULT_TOPIC = "results"

WORKER_ID = "worker-" + str(uuid.uuid4())[:5].upper()
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

consumer = KafkaConsumer(
    TASK_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id="worker-group",
)

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
)

def _resolve_binary_path(app_id):
    manifest_path = os.path.join(REPO_ROOT, "dist", f"{app_id}_manifest.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as mf:
                manifest = json.load(mf)
            binary_path = manifest.get("binary_path")
            if binary_path and os.path.exists(binary_path):
                return binary_path
        except Exception:
            pass

    direct_binary = os.path.join(REPO_ROOT, "dist", f"{app_id}_app")
    if os.path.exists(direct_binary):
        return direct_binary

    direct_binary_exe = direct_binary + ".exe"
    if os.path.exists(direct_binary_exe):
        return direct_binary_exe

    return None


def execute_task(task):
    app_id = task.get("app_id")
    agent_name = task.get("agent", "planner")
    input_data = task.get("input", "")

    if not app_id:
        return "ERROR: Missing required task field: app_id"

    executable_path = _resolve_binary_path(app_id)
    if not executable_path:
        return (
            f"ERROR: Executable not found for app '{app_id}'. "
            f"Package first: python system/packager/packager.py --app-id {app_id}"
        )

    cmd = [executable_path, "--agent", agent_name, "--input", input_data]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        return f"ERROR running executable '{os.path.basename(executable_path)}': {err}"
    return res.stdout.strip()


def main():
    print("=" * 50)
    print(f"  Worker Node: {WORKER_ID}")
    print(f"  Listening on topic: '{TASK_TOPIC}'")
    print("=" * 50)

    for message in consumer:
        task = message.value
        task_id = task.get("task_id", "unknown")
        print(
            f"\n[{WORKER_ID}] Task received: {task_id[:8]}... "
            f"app='{task.get('app_id')}' agent='{task.get('agent')}'"
        )

        start = time.time()
        try:
            output = execute_task(task)
            status = "done"
        except Exception as exc:
            output = f"ERROR during task execution: {exc}"
            status = "error"
        elapsed = round(time.time() - start, 3)

        result = {
            "task_id": task_id,
            "output": output,
            "worker_id": WORKER_ID,
            "elapsed_s": elapsed,
            "status": status,
        }

        producer.send(RESULT_TOPIC, result)
        producer.flush()

        print(f"[{WORKER_ID}] Result sent  : {task_id[:8]}... ({elapsed}s)")
        print(f"[{WORKER_ID}] Output       : {str(output)[:140]}")


if __name__ == "__main__":
    main()
