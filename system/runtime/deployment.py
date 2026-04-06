import os
from typing import Any, Dict, List

try:
    import yaml
except Exception:  # pragma: no cover - handled by runtime fallback
    yaml = None


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read_yaml_file(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {}
    if yaml is None:
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        return {}
    return loaded


def resolve_platform_runtime() -> Dict[str, Any]:
    runtime_path = os.path.join(REPO_ROOT, "config", "platform", "runtime.yaml")
    kafka_path = os.path.join(REPO_ROOT, "config", "platform", "kafka.yaml")

    runtime_cfg = _read_yaml_file(runtime_path)
    kafka_cfg = _read_yaml_file(kafka_path)

    runtime = runtime_cfg.get("runtime", runtime_cfg)
    kafka = kafka_cfg.get("kafka", kafka_cfg)

    deployment = runtime.get("deployment", {})
    return {
        "default_entry_point": runtime.get("default_entry_point", "main:app"),
        "default_model": runtime.get("default_model", "gemini-2.5-flash-lite"),
        "logical_instances": int(deployment.get("logical_instances", 1)),
        "physical_instances_per_logical": int(deployment.get("physical_instances_per_logical", 1)),
        "task_timeout_s": int(deployment.get("task_timeout_s", 60)),
        "worker_startup_delay_s": float(deployment.get("worker_startup_delay_s", 1.0)),
        "kafka_broker": kafka.get("broker", "localhost:9092"),
        "task_topic": kafka.get("task_topic", "tasks"),
        "result_topic": kafka.get("result_topic", "results"),
        "worker_group": kafka.get("worker_group", "worker-group"),
        "orchestrator_group": kafka.get("orchestrator_group", "orchestrator-group"),
    }


def _resolve_app_yaml(app_id: str) -> Dict[str, Any]:
    central_path = os.path.join(REPO_ROOT, "config", "application", f"{app_id}.yaml")
    local_path = os.path.join(REPO_ROOT, "apps", app_id, "app.yaml")

    cfg = _read_yaml_file(central_path)
    if not cfg:
        cfg = _read_yaml_file(local_path)
    return cfg.get("app", cfg)


def _normalize_logical_instances(app_cfg: Dict[str, Any], default_agent: str) -> List[Dict[str, Any]]:
    deployment = app_cfg.get("deployment", {})
    configured = deployment.get("logical_instances", [])
    if not configured:
        return [
            {
                "id": "default",
                "default_agent": default_agent,
                "physical_instances": int(deployment.get("physical_instances_per_logical", 1)),
            }
        ]

    logical_instances: List[Dict[str, Any]] = []
    for item in configured:
        if not isinstance(item, dict):
            continue
        logical_instances.append(
            {
                "id": str(item.get("id", "default")),
                "default_agent": str(item.get("default_agent", default_agent)),
                "physical_instances": int(item.get("physical_instances", 1)),
            }
        )

    return logical_instances or [
        {
            "id": "default",
            "default_agent": default_agent,
            "physical_instances": 1,
        }
    ]


def resolve_app_deployment(app_id: str, logical_instance_id: str = "") -> Dict[str, Any]:
    app_cfg = _resolve_app_yaml(app_id)
    default_agent = app_cfg.get("default_agent", "planner")
    logical_instances = _normalize_logical_instances(app_cfg, default_agent)

    selected = logical_instances[0]
    if logical_instance_id:
        for instance in logical_instances:
            if instance["id"] == logical_instance_id:
                selected = instance
                break

    return {
        "app_id": app_id,
        "entry_point": app_cfg.get("entry_point", "main:app"),
        "default_agent": default_agent,
        "logical_instances": logical_instances,
        "selected_logical_instance": selected,
    }
