import json
import hashlib
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel
from kafka.admin import KafkaAdminClient, NewPartitions, NewTopic
from kafka.errors import TopicAlreadyExistsError
from kafka import KafkaConsumer, KafkaProducer

from system.runtime.deployment import resolve_app_deployment, resolve_platform_runtime


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("master")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
runtime_cfg = resolve_platform_runtime()
KAFKA_BROKER = os.environ.get("KAFKA_BROKER", runtime_cfg["kafka_broker"])
TASK_TOPIC = runtime_cfg["task_topic"]
RESULT_TOPIC = runtime_cfg["result_topic"]
TASK_TOPIC_PARTITIONS = int(os.environ.get("TASK_TOPIC_PARTITIONS", "6"))
RESULT_TOPIC_PARTITIONS = int(os.environ.get("RESULT_TOPIC_PARTITIONS", "3"))
TOPIC_REPLICATION_FACTOR = int(os.environ.get("KAFKA_TOPIC_REPLICATION_FACTOR", "1"))

AUTH_ENABLED = _env_bool("PLATFORM_AUTH_ENABLED", True)
AUTH_USERNAME = os.environ.get("PLATFORM_AUTH_USERNAME", "admin")
AUTH_PASSWORD = os.environ.get("PLATFORM_AUTH_PASSWORD", "admin123")
TOKEN_TTL_S = int(os.environ.get("PLATFORM_TOKEN_TTL_S", "3600"))

_results = {}
_results_lock = threading.Lock()
_physical_round_robin = {}
_physical_rr_lock = threading.Lock()
_partition_round_robin = {}
_partition_rr_lock = threading.Lock()
_token_store: Dict[str, Dict[str, Any]] = {}
_token_store_lock = threading.Lock()
_app_lifecycle_managers: Dict[str, "AppLifecycleManager"] = {}
_app_lifecycle_managers_lock = threading.Lock()

producer = KafkaProducer(
    bootstrap_servers=KAFKA_BROKER,
    key_serializer=lambda k: k.encode("utf-8") if isinstance(k, str) else k,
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
    logger.info("master result listener started")
    for message in result_consumer:
        result = message.value
        task_id = result.get("task_id")
        with _results_lock:
            _results[task_id] = result
        if task_id:
            logger.info("result received task_id=%s", task_id[:8])


def _ensure_kafka_topics() -> None:
    admin = KafkaAdminClient(bootstrap_servers=KAFKA_BROKER)
    try:
        existing = set(admin.list_topics())
        to_create = []
        if TASK_TOPIC not in existing:
            to_create.append(
                NewTopic(
                    name=TASK_TOPIC,
                    num_partitions=max(1, TASK_TOPIC_PARTITIONS),
                    replication_factor=max(1, TOPIC_REPLICATION_FACTOR),
                )
            )
        if RESULT_TOPIC not in existing:
            to_create.append(
                NewTopic(
                    name=RESULT_TOPIC,
                    num_partitions=max(1, RESULT_TOPIC_PARTITIONS),
                    replication_factor=max(1, TOPIC_REPLICATION_FACTOR),
                )
            )

        if to_create:
            admin.create_topics(new_topics=to_create, validate_only=False)
            logger.info(
                "created kafka topics=%s",
                ",".join(topic.name for topic in to_create),
            )

        metadata = admin.describe_topics([TASK_TOPIC, RESULT_TOPIC])
        create_partitions_payload = {}
        for topic_meta in metadata:
            topic_name = topic_meta.get("topic")
            partitions = topic_meta.get("partitions") or []
            current_count = len(partitions)
            if topic_name == TASK_TOPIC and current_count < max(1, TASK_TOPIC_PARTITIONS):
                create_partitions_payload[TASK_TOPIC] = NewPartitions(total_count=max(1, TASK_TOPIC_PARTITIONS))
            if topic_name == RESULT_TOPIC and current_count < max(1, RESULT_TOPIC_PARTITIONS):
                create_partitions_payload[RESULT_TOPIC] = NewPartitions(total_count=max(1, RESULT_TOPIC_PARTITIONS))

        if create_partitions_payload:
            admin.create_partitions(create_partitions_payload)
            logger.info("expanded topic partitions=%s", ",".join(create_partitions_payload.keys()))
    except TopicAlreadyExistsError:
        logger.info("kafka topics already exist")
    except Exception as exc:
        logger.warning("unable to ensure kafka topics: %s", exc)
    finally:
        admin.close()


def _partition_for_task(
    logical_instance_id: str,
    target_physical_instance: int,
    physical_instance_count: int,
    partition_count: int,
) -> int:
    if partition_count <= 1:
        return 0

    physical_count = max(1, physical_instance_count)
    target = max(1, target_physical_instance)
    slots_per_physical = max(1, partition_count // physical_count)

    start = (target - 1) * slots_per_physical
    end = start + slots_per_physical
    if target == physical_count:
        end = partition_count
    if start >= partition_count:
        start = (target - 1) % partition_count
        end = min(partition_count, start + 1)

    candidates = list(range(start, max(start + 1, end)))
    if not candidates:
        route_key = f"{logical_instance_id}:{target_physical_instance}"
        digest = hashlib.sha256(route_key.encode("utf-8")).hexdigest()
        return int(digest, 16) % partition_count

    rr_key = f"{logical_instance_id}:{target_physical_instance}"
    with _partition_rr_lock:
        current = _partition_round_robin.get(rr_key, 0)
        selected = candidates[current % len(candidates)]
        _partition_round_robin[rr_key] = current + 1

    return selected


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
    partition_count = len(producer.partitions_for(TASK_TOPIC) or set()) or max(1, TASK_TOPIC_PARTITIONS)
    task_partition = _partition_for_task(
        effective_logical_instance_id,
        effective_target_physical,
        physical_instances,
        partition_count,
    )
    route_key = f"{effective_logical_instance_id}:{effective_target_physical}"

    task = {
        "task_id": task_id,
        "app_id": app_id,
        "entry_point": effective_entry_point,
        "agent": effective_agent_name,
        "input": input_data,
        "logical_instance_id": effective_logical_instance_id,
        "physical_instance_count": physical_instances,
        "target_physical_instance": effective_target_physical,
        "partition": task_partition,
        "route_key": route_key,
        "timestamp": time.time(),
    }
    producer.send(TASK_TOPIC, value=task, key=route_key, partition=task_partition)
    producer.flush()
    logger.info(
        "task sent app=%s entry=%s agent=%s logical=%s physical=%s/%s partition=%s task_id=%s",
        app_id,
        entry_point,
        effective_agent_name,
        effective_logical_instance_id,
        effective_target_physical,
        physical_instances,
        task_partition,
        task_id[:8],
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


def _is_valid_app_id(app_id: str) -> bool:
    if not app_id or not isinstance(app_id, str):
        return False

    app_dir = os.path.join(REPO_ROOT, "apps", app_id)
    config_yaml = os.path.join(REPO_ROOT, "config", "application", f"{app_id}.yaml")
    local_yaml = os.path.join(app_dir, f"{app_id}.yaml")
    return os.path.isdir(app_dir) and (os.path.exists(config_yaml) or os.path.exists(local_yaml))


class AppLifecycleManager:
    def __init__(self, app_id: str, check_interval_s: float = 2.0):
        self.app_id = app_id
        self.check_interval_s = check_interval_s
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._threads: Dict[str, threading.Thread] = {}
        self._processes: Dict[str, subprocess.Popen] = {}
        self._cached_deployment: Optional[Dict[str, Any]] = None  # Cache deployment config once started
        self._monitor_thread = threading.Thread(target=self._monitor, daemon=True)
        self._monitor_thread.start()

    def _monitor(self) -> None:
        while not self._stop_event.wait(self.check_interval_s):
            self._ensure_workers()

    def _spawn_worker(self, logical_instance_id: str, physical_instance_id: int) -> subprocess.Popen:
        env = os.environ.copy()
        env["KAFKA_BROKER"] = KAFKA_BROKER
        env["WORKER_GROUP"] = f"{runtime_cfg['worker_group']}-{self.app_id}"
        env["WORKER_APP_ID"] = self.app_id
        env["WORKER_LOGICAL_INSTANCE_ID"] = logical_instance_id
        env["WORKER_PHYSICAL_INSTANCE_ID"] = str(physical_instance_id)

        process = subprocess.Popen(
            [sys.executable, "-m", "system.worker.worker"],
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            close_fds=True,
        )
        logger.info(
            "app lifecycle worker started app=%s logical=%s physical=%s pid=%s",
            self.app_id,
            logical_instance_id,
            physical_instance_id,
            process.pid,
        )
        return process

    def _worker_thread(self, logical_instance_id: str, physical_instance_id: int) -> None:
        worker_key = f"{logical_instance_id}:{physical_instance_id}"
        while not self._stop_event.is_set():
            process = self._spawn_worker(logical_instance_id, physical_instance_id)
            with self._lock:
                self._processes[worker_key] = process
            process.wait()
            with self._lock:
                self._processes.pop(worker_key, None)
            if not self._stop_event.is_set():
                time.sleep(1)  # Restart delay

    def _ensure_workers(self) -> None:
        # Use cached deployment config if available, otherwise read current config
        deployment = self._cached_deployment or resolve_app_deployment(self.app_id)
        if not deployment:
            return

        desired_workers = set()
        for logical_instance in deployment["logical_instances"]:
            logical_id = logical_instance.get("id", "default")
            physical_count = int(logical_instance.get("physical_instances", 1))
            for physical_instance_id in range(1, physical_count + 1):
                worker_key = f"{logical_id}:{physical_instance_id}"
                desired_workers.add(worker_key)

        with self._lock:
            # Start new threads for new workers
            for worker_key in desired_workers:
                if worker_key not in self._threads:
                    logical_id, physical_id = worker_key.split(":")
                    thread = threading.Thread(target=self._worker_thread, args=(logical_id, int(physical_id)), daemon=True)
                    self._threads[worker_key] = thread
                    thread.start()

            # Stop threads for removed workers (only if we have cached config - don't adjust running config)
            if self._cached_deployment:
                for worker_key in list(self._threads.keys()):
                    if worker_key not in desired_workers:
                        self._threads.pop(worker_key, None)
                        process = self._processes.pop(worker_key, None)
                        if process and process.poll() is None:
                            process.terminate()
                            process.wait(timeout=5)

    def ensure_started(self) -> Dict[str, Any]:
        # Cache deployment config on first start to prevent changes during runtime
        if self._cached_deployment is None:
            self._cached_deployment = resolve_app_deployment(self.app_id)
        self._ensure_workers()
        return self.status()

    def stop(self) -> Dict[str, Any]:
        self._stop_event.set()
        self._monitor_thread.join(timeout=5)
        stopped = 0
        workers = []
        with self._lock:
            for worker_key, thread in list(self._threads.items()):
                thread.join(timeout=5)
                process = self._processes.pop(worker_key, None)
                if process and process.poll() is None:
                    try:
                        process.terminate()
                        process.wait(timeout=5)
                    except Exception:
                        process.kill()
                    stopped += 1
                workers.append({
                    "worker_key": worker_key,
                    "pid": process.pid if process else None,
                    "status": "stopped",
                })
            self._threads.clear()
            self._processes.clear()

        return {
            "app_id": self.app_id,
            "workers_stopped": stopped,
            "workers": workers,
        }

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "app_id": self.app_id,
                "worker_count": len(self._processes),
                "workers": [
                    {
                        "worker_key": worker_key,
                        "pid": process.pid if process else None,
                        "status": "running" if process and process.poll() is None else "stopped",
                    }
                    for worker_key, process in self._processes.items()
                ],
            }


def _get_app_lifecycle_manager(app_id: str) -> AppLifecycleManager:
    if not _is_valid_app_id(app_id):
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    with _app_lifecycle_managers_lock:
        manager = _app_lifecycle_managers.get(app_id)
        if manager is None:
            manager = AppLifecycleManager(app_id)
            _app_lifecycle_managers[app_id] = manager
    return manager


def _ensure_app_lifecycle_for_app(app_id: str) -> Dict[str, Any]:
    manager = _get_app_lifecycle_manager(app_id)
    return manager.ensure_started()


def _stop_app_lifecycle_for_app(app_id: str) -> Dict[str, Any]:
    with _app_lifecycle_managers_lock:
        manager = _app_lifecycle_managers.pop(app_id, None)
    if manager is None:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' lifecycle manager not found")
    return manager.stop()


def _status_app_lifecycle(app_id: str) -> Dict[str, Any]:
    manager = _get_app_lifecycle_manager(app_id)
    return manager.status()


# ── FastAPI App ───────────────────────────────

app = FastAPI(title="Distributed Agent Platform - Master Node")


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in: int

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


def _parse_bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        return ""
    prefix = "bearer "
    lowered = authorization.lower()
    if not lowered.startswith(prefix):
        return ""
    return authorization[len(prefix):].strip()


def _create_token(username: str) -> Dict[str, Any]:
    token = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + max(60, TOKEN_TTL_S)
    with _token_store_lock:
        _token_store[token] = {
            "username": username,
            "issued_at": int(time.time()),
            "expires_at": expires_at,
        }
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": max(60, TOKEN_TTL_S),
    }


def _require_auth(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    if not AUTH_ENABLED:
        return {"username": "auth-disabled"}

    token = _parse_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")

    now_ts = int(time.time())
    with _token_store_lock:
        session = _token_store.get(token)
        if not session:
            raise HTTPException(status_code=401, detail="Invalid token")
        if int(session.get("expires_at", 0)) <= now_ts:
            _token_store.pop(token, None)
            raise HTTPException(status_code=401, detail="Token expired")
        return session

@app.on_event("startup")
async def startup_event():
    """Start the background result listener thread when API starts."""
    _ensure_kafka_topics()
    logger.info("master startup auth_enabled=%s kafka_broker=%s", AUTH_ENABLED, KAFKA_BROKER)
    listener_thread = threading.Thread(target=_listen_for_results, daemon=True)
    listener_thread.start()


@app.post("/auth/login", response_model=LoginResponse)
async def login(request: LoginRequest):
    if not AUTH_ENABLED:
        return {
            "access_token": "auth-disabled",
            "token_type": "bearer",
            "expires_in": 365 * 24 * 3600,
        }

    if request.username != AUTH_USERNAME or request.password != AUTH_PASSWORD:
        logger.warning("login denied user=%s", request.username)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token_data = _create_token(request.username)
    logger.info("login success user=%s", request.username)
    return token_data


@app.get("/auth/validate")
async def validate_token(validated: Dict[str, Any] = Depends(_require_auth)):
    return {
        "valid": True,
        "username": validated.get("username", "unknown"),
        "expires_at": validated.get("expires_at"),
    }

@app.post("/submit", response_model=TaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_task(request: TaskRequest, _session: Dict[str, Any] = Depends(_require_auth)):
    """Submit a task to the Kafka tasks topic."""
    _ensure_app_lifecycle_for_app(request.app_id)
    task_id = send_task(
        app_id=request.app_id,
        entry_point=request.entry_point or "",
        agent_name=request.agent or "",
        input_data=request.input,
        logical_instance_id=request.logical_instance_id or "",
        target_physical_instance=request.target_physical_instance,
    )
    return {"task_id": task_id, "status": "submitted"}

@app.post("/apps/{app_id}/lifecycle/start")
async def start_app_lifecycle(app_id: str, _session: Dict[str, Any] = Depends(_require_auth)):
    summary = _ensure_app_lifecycle_for_app(app_id)
    return {"status": "started", **summary}

@app.post("/apps/{app_id}/lifecycle/stop")
async def stop_app_lifecycle(app_id: str, _session: Dict[str, Any] = Depends(_require_auth)):
    summary = _stop_app_lifecycle_for_app(app_id)
    return {"status": "stopped", **summary}

@app.get("/apps/{app_id}/lifecycle")
async def app_lifecycle_status(app_id: str, _session: Dict[str, Any] = Depends(_require_auth)):
    summary = _status_app_lifecycle(app_id)
    return {"status": "ok", **summary}

@app.get("/result/{task_id}")
async def get_result(task_id: str, _session: Dict[str, Any] = Depends(_require_auth)):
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
