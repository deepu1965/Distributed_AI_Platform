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


def _load_app_from_task(app_id, entry_point):
    """Load app object from apps/<app_id>/<module>.py:<symbol>."""
    if not app_id:
        raise ValueError("Missing required task field: app_id")

    module_name = "main"
    symbol_name = "app"
    if entry_point:
        if ":" not in entry_point:
            raise ValueError("entry_point must be in '<module>:<symbol>' format")
        module_name, symbol_name = entry_point.split(":", 1)

    app_root = os.path.join(REPO_ROOT, "apps", app_id)
    module_file = os.path.join(app_root, *module_name.split(".")) + ".py"

    if not os.path.exists(module_file):
        raise FileNotFoundError(f"App module not found: {module_file}")

    spec_name = f"runtime_{app_id}_{module_name.replace('.', '_')}"
    spec = importlib.util.spec_from_file_location(spec_name, module_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not create import spec for {module_file}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if not hasattr(module, symbol_name):
        raise AttributeError(f"Symbol '{symbol_name}' not found in module '{module_name}'")

    app_obj = getattr(module, symbol_name)
    if not hasattr(app_obj, "get_agent"):
        raise TypeError("Loaded symbol is not a valid AgentApp-like object")

    return app_obj


def execute_task(task):
    app_id = task.get("app_id")
    entry_point = task.get("entry_point", "main:app")
    agent_name = task.get("agent", "planner")
    input_data = task.get("input", "")

    app = _load_app_from_task(app_id, entry_point)
    agent = app.get_agent(agent_name)
    if not agent:
        return f"ERROR: agent '{agent_name}' not registered in app '{app_id}'. Available: {app.list_agents()}"

    return agent.run(input_data)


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
