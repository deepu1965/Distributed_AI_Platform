import importlib.util
import json
import os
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


import subprocess

def execute_task(task):
    app_id = task.get("app_id")
    agent_name = task.get("agent", "planner")
    input_data = task.get("input", "")

    if not app_id:
        return "ERROR: Missing required task field: app_id"

    # 1. Check if a standalone compiled binary exists in dist/
    executable_path = os.path.join(REPO_ROOT, "dist", f"{app_id}_app")
    if os.path.exists(executable_path):
        cmd = [executable_path, "--agent", agent_name, "--input", input_data]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return f"ERROR running executable '{app_id}_app': {res.stderr.strip()}"
        return res.stdout.strip()
    
    # Check for windows .exe equivalent
    if os.path.exists(executable_path + ".exe"):
        cmd = [executable_path + ".exe", "--agent", agent_name, "--input", input_data]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return f"ERROR running executable '{app_id}_app.exe': {res.stderr.strip()}"
        return res.stdout.strip()
        
    # 2. Fallback: run the raw python file directly as an isolated subprocess
    main_py_path = os.path.join(REPO_ROOT, "apps", app_id, "main.py")
    if os.path.exists(main_py_path):
        cmd = [sys.executable, main_py_path, "--agent", agent_name, "--input", input_data]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return f"ERROR running python script '{main_py_path}': {res.stderr.strip()}"
        return res.stdout.strip()
        
    return f"ERROR: Neither executable nor main.py found for app '{app_id}'"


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
