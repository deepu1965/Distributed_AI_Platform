import json
import os
import subprocess
import sys
import time
import uuid

from kafka import KafkaConsumer, KafkaProducer

from system.runtime.deployment import resolve_app_runtime_env, resolve_platform_runtime

runtime_cfg = resolve_platform_runtime()
KAFKA_BROKER = os.environ.get("KAFKA_BROKER", runtime_cfg["kafka_broker"])
TASK_TOPIC = runtime_cfg["task_topic"]
RESULT_TOPIC = runtime_cfg["result_topic"]
WORKER_GROUP = os.environ.get("WORKER_GROUP", runtime_cfg["worker_group"])

WORKER_ID = "worker-" + str(uuid.uuid4())[:5].upper()
WORKER_APP_ID = os.environ.get("WORKER_APP_ID", "").strip().lower()
WORKER_LOGICAL_INSTANCE_ID = os.environ.get("WORKER_LOGICAL_INSTANCE_ID", "")
WORKER_PHYSICAL_INSTANCE_ID = int(os.environ.get("WORKER_PHYSICAL_INSTANCE_ID", "0") or 0)
ALLOW_MAIN_PY_FALLBACK = os.environ.get("ALLOW_MAIN_PY_FALLBACK", "false").strip().lower() in {
    "1",
    "true",
    "yes",
}
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

consumer = KafkaConsumer(
    TASK_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id=WORKER_GROUP,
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
            if binary_path:
                # Handle both absolute and relative paths
                if not os.path.isabs(binary_path):
                    binary_path = os.path.join(REPO_ROOT, binary_path)
                if os.path.exists(binary_path):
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


def _resolve_main_py_path(app_id):
    main_py = os.path.join(REPO_ROOT, "apps", app_id, "main.py")
    if os.path.exists(main_py):
        return main_py
    return None


def _should_process_task(task: dict) -> bool:
    if WORKER_APP_ID and task.get("app_id", "").strip().lower() != WORKER_APP_ID:
        return False
    if WORKER_LOGICAL_INSTANCE_ID:
        if task.get("logical_instance_id", "default") != WORKER_LOGICAL_INSTANCE_ID:
            return False
    if WORKER_PHYSICAL_INSTANCE_ID:
        if int(task.get("target_physical_instance", 1) or 1) != WORKER_PHYSICAL_INSTANCE_ID:
            return False
    return True


def execute_task(task):
    app_id = task.get("app_id")
    agent_name = task.get("agent", "planner")
    input_data = task.get("input", "")
    logical_instance_id = task.get("logical_instance_id", "default")
    physical_instance_id = int(task.get("target_physical_instance", 1) or 1)
    task_id = task.get("task_id", "")

    if not app_id:
        return "ERROR: Missing required task field: app_id"

    process_env = os.environ.copy()
    process_env["KAFKA_BROKER"] = KAFKA_BROKER
    process_env["LOGICAL_INSTANCE_ID"] = logical_instance_id
    process_env["PHYSICAL_INSTANCE_ID"] = str(physical_instance_id)
    if task_id:
        process_env["TASK_ID"] = task_id

    # App-scoped runtime env is sourced from config/application/<app_id>.yaml.
    # This removes manual export requirements for API keys/models.
    for env_name, env_value in resolve_app_runtime_env(app_id).items():
        process_env[env_name] = env_value

    executable_path = _resolve_binary_path(app_id)
    main_py_path = _resolve_main_py_path(app_id)
    
    if executable_path:
        print(f"[{WORKER_ID}] Running EXECUTABLE: {executable_path}")
        exe_cmd = [executable_path, "--agent", agent_name, "--input", input_data]
        exe_res = subprocess.run(exe_cmd, capture_output=True, text=True, env=process_env)
        if exe_res.returncode == 0:
            return exe_res.stdout.strip()

        exe_err = exe_res.stderr.strip() or exe_res.stdout.strip()

        # Executable failed — try Python source as fallback
        main_py_path = _resolve_main_py_path(app_id)
        if main_py_path:
            print(f"[{WORKER_ID}] Executable failed, fallback to Python source: {main_py_path}")
            py_cmd = [sys.executable, main_py_path, "--agent", agent_name, "--input", input_data]
            py_res = subprocess.run(py_cmd, capture_output=True, text=True, env=process_env)
            if py_res.returncode == 0:
                return py_res.stdout.strip()

            py_err = py_res.stderr.strip() or py_res.stdout.strip()
            return (
                f"ERROR running app '{app_id}'. "
                f"executable failed: {exe_err} | main.py failed: {py_err}"
            )

        return f"ERROR running executable '{os.path.basename(executable_path)}': {exe_err}"

    # No executable found — fall back to main.py
    main_py_path = _resolve_main_py_path(app_id)
    if main_py_path:
        print(f"[{WORKER_ID}] No executable found, running Python source: {main_py_path}")
        py_cmd = [sys.executable, main_py_path, "--agent", agent_name, "--input", input_data]
        py_res = subprocess.run(py_cmd, capture_output=True, text=True, env=process_env)
        if py_res.returncode == 0:
            return py_res.stdout.strip()

        py_err = py_res.stderr.strip() or py_res.stdout.strip()
        return f"ERROR running app '{app_id}' via main.py: {py_err}"

    return (
        f"ERROR: App '{app_id}' has no runnable executable or main.py. "
        f"Expected dist/{app_id}_app(.exe) or apps/{app_id}/main.py"
    )


def main():
    print("=" * 50)
    print(f"  Worker Node: {WORKER_ID}")
    print(f"  Listening on topic: '{TASK_TOPIC}'")
    print("=" * 50)

    for message in consumer:
        task = message.value
        task_id = task.get("task_id", "unknown")

        if not _should_process_task(task):
            continue

        print(
            f"\n[{WORKER_ID}] Task received: {task_id[:8]}... "
            f"app='{task.get('app_id')}' agent='{task.get('agent')}' "
            f"li='{task.get('logical_instance_id', 'default')}' "
            f"pi={task.get('target_physical_instance', 1)}/{task.get('physical_instance_count', 1)}"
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
            "logical_instance_id": task.get("logical_instance_id", "default"),
            "physical_instance_id": task.get("target_physical_instance", 1),
            "elapsed_s": elapsed,
            "status": status,
        }

        producer.send(RESULT_TOPIC, result)
        producer.flush()

        print(f"[{WORKER_ID}] Result sent  : {task_id[:8]}... ({elapsed}s)")
        print(f"[{WORKER_ID}] Output       : {str(output)[:140]}")


if __name__ == "__main__":
    main()
