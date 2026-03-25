import json
import os
import threading
import time
import uuid

from fastapi import FastAPI, status
from pydantic import BaseModel
from kafka import KafkaConsumer, KafkaProducer

KAFKA_BROKER = os.environ.get("KAFKA_BROKER", "localhost:9092")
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


# ── FastAPI App ───────────────────────────────

app = FastAPI(title="Distributed Agent Platform - Master Node")

class TaskRequest(BaseModel):
    app_id: str
    entry_point: str
    agent: str
    input: str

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
    task_id = send_task(request.app_id, request.entry_point, request.agent, request.input)
    return {"task_id": task_id, "status": "submitted"}

@app.get("/result/{task_id}")
async def get_result(task_id: str):
    """Retrieve the result of a task if it's completed."""
    with _results_lock:
        if task_id in _results:
            return _results.pop(task_id)
        
    return {"task_id": task_id, "status": "pending or not found"}


def main():
    import uvicorn
    print("=" * 50)
    print("  Distributed Agent Platform - Master Node API")
    print("=" * 50)
    uvicorn.run("system.orchestrator.master:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
