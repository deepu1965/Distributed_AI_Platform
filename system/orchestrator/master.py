import json
import os
import threading
import time
import uuid
from typing import Optional

from fastapi import FastAPI, status
from pydantic import BaseModel
from kafka import KafkaAdminClient, KafkaConsumer, KafkaProducer

from system.runtime.deployment import resolve_app_deployment, resolve_platform_runtime

runtime_cfg = resolve_platform_runtime()
KAFKA_BROKER = os.environ.get("KAFKA_BROKER", runtime_cfg["kafka_broker"])
TASK_TOPIC = runtime_cfg["task_topic"]
RESULT_TOPIC = runtime_cfg["result_topic"]

_results = {}
_results_lock = threading.Lock()
_physical_round_robin = {}
_physical_rr_lock = threading.Lock()

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
)

result_consumer = KafkaConsumer(
    RESULT_TOPIC,
    bootstrap_servers=KAFKA_BROKER,
    value_deserializer=lambda m: json.loads(m.decode("utf-8")),
    auto_offset_reset="earliest",
    group_id=runtime_cfg["orchestrator_group"],
)

START_TIME = time.time()


def _listen_for_results():
    print("[Master] Listening for results...")
    for message in result_consumer:
        result = message.value
        task_id = result.get("task_id")
        with _results_lock:
            _results[task_id] = result
        print(f"[Master] Result received for task {task_id[:8]}...")


def _pick_physical_instance(logical_instance_id: str, total_physical_instances: int) -> int:
    if total_physical_instances <= 1:
        return 1

    with _physical_rr_lock:
        current = _physical_round_robin.get(logical_instance_id, 0)
        chosen = (current % total_physical_instances) + 1
        _physical_round_robin[logical_instance_id] = current + 1
        return chosen


def send_task(
    *,
    app_id: str,
    entry_point: str,
    agent_name: str,
    input_data: str,
    logical_instance_id: str = "",
    target_physical_instance: Optional[int] = None,
):
    """Send a task with deployment-aware routing metadata."""
    deployment = resolve_app_deployment(app_id, logical_instance_id)
    selected = deployment["selected_logical_instance"]

    effective_logical_instance_id = selected["id"]
    effective_entry_point = entry_point or deployment["entry_point"]
    effective_agent_name = agent_name or selected.get("default_agent") or deployment["default_agent"]
    physical_instances = int(selected.get("physical_instances", 1))
    effective_target_physical = (
        int(target_physical_instance)
        if target_physical_instance
        else _pick_physical_instance(effective_logical_instance_id, physical_instances)
    )

    task_id = str(uuid.uuid4())
    task = {
        "task_id": task_id,
        "app_id": app_id,
        "entry_point": effective_entry_point,
        "agent": effective_agent_name,
        "input": input_data,
        "logical_instance_id": effective_logical_instance_id,
        "physical_instance_count": physical_instances,
        "target_physical_instance": effective_target_physical,
        "timestamp": time.time(),
    }
    producer.send(TASK_TOPIC, task)
    producer.flush()
    print(
        f"[Master] Task sent -> app='{app_id}' entry='{entry_point}' "
        f"agent='{effective_agent_name}' li='{effective_logical_instance_id}' "
        f"pi={effective_target_physical}/{physical_instances} task_id={task_id[:8]}..."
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


def _kafka_connected() -> bool:
    try:
        admin = KafkaAdminClient(
            bootstrap_servers=KAFKA_BROKER,
            request_timeout_ms=3000,
            api_version_auto_timeout_ms=3000,
        )
        try:
            admin.list_topics()
            return True
        finally:
            admin.close()
    except Exception:
        return False


# ── FastAPI App ───────────────────────────────

app = FastAPI(title="Distributed Agent Platform - Master Node")

class TaskRequest(BaseModel):
    app_id: str
    entry_point: Optional[str] = ""
    agent: Optional[str] = ""
    input: str
    logical_instance_id: Optional[str] = ""
    target_physical_instance: Optional[int] = None

class TaskResponse(BaseModel):
    task_id: str
    status: str

@app.on_event("startup")
async def startup_event():
    """Start the background result listener thread when API starts."""
    listener_thread = threading.Thread(target=_listen_for_results, daemon=True)
    listener_thread.start()

@app.post("/submit", response_model=TaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_task(request: TaskRequest):
    """Submit a task to the Kafka tasks topic."""
    task_id = send_task(
        app_id=request.app_id,
        entry_point=request.entry_point or "",
        agent_name=request.agent or "",
        input_data=request.input,
        logical_instance_id=request.logical_instance_id or "",
        target_physical_instance=request.target_physical_instance,
    )
    return {"task_id": task_id, "status": "submitted"}

@app.get("/result/{task_id}")
async def get_result(task_id: str):
    """Retrieve the result of a task if it's completed."""
    with _results_lock:
        if task_id in _results:
            return _results.pop(task_id)
        
    return {"task_id": task_id, "status": "pending or not found"}


@app.get("/health")
async def health():
    with _results_lock:
        pending_results = len(_results)

    connected = _kafka_connected()
    return {
        "status": "ok" if connected else "degraded",
        "kafka_connected": connected,
        "broker": KAFKA_BROKER,
        "uptime_s": round(time.time() - START_TIME, 3),
        "pending_results": pending_results,
        "task_topic": TASK_TOPIC,
        "result_topic": RESULT_TOPIC,
    }


def main():
    import uvicorn
    print("=" * 50)
    print("  Distributed Agent Platform - Master Node API")
    print("=" * 50)
    uvicorn.run("system.orchestrator.master:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
