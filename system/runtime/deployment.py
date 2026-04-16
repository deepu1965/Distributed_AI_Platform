import os
import re
from typing import Any, Dict, List

try:
    import yaml
except Exception:  # pragma: no cover - handled by runtime fallback
    yaml = None


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _read_yaml_file(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {}

    if yaml is not None:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                loaded = yaml.safe_load(handle) or {}
            if isinstance(loaded, dict):
                return loaded
        except Exception:
            pass

    # Minimal fallback parser for environments without PyYAML.
    # Supports top-level key/value and one nested mapping level.
    parsed: Dict[str, Any] = {}
    current_section = ""
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            indent = len(line) - len(line.lstrip())

            if stripped.endswith(":") and indent == 0:
                current_section = stripped[:-1]
                parsed[current_section] = {}
                continue

            if ":" in stripped and indent == 0:
                key, value = stripped.split(":", 1)
                parsed[key.strip()] = value.strip().strip('"').strip("'")
                current_section = ""
                continue

            if ":" in stripped and current_section and indent > 0:
                key, value = stripped.split(":", 1)
                section = parsed.get(current_section)
                if isinstance(section, dict):
                    section[key.strip()] = value.strip().strip('"').strip("'")

    return parsed


def resolve_platform_runtime() -> Dict[str, Any]:
    runtime_path = os.path.join(REPO_ROOT, "config", "platform", "runtime.yaml")
    kafka_path = os.path.join(REPO_ROOT, "config", "platform", "kafka.yaml")

    runtime_cfg = _read_yaml_file(runtime_path)
    kafka_cfg = _read_yaml_file(kafka_path)

    runtime = runtime_cfg.get("runtime", runtime_cfg)
    kafka = kafka_cfg.get("kafka", kafka_cfg)

    deployment = runtime.get("deployment", {})
    default_entry_point = runtime.get("default_entry_point", "main:app")
    default_model = runtime.get("default_model", "gemini-2.5-flash-lite")

    logical_instances = int(deployment.get("logical_instances", 1))
    physical_instances_per_logical = int(deployment.get("physical_instances_per_logical", 1))
    task_timeout_s = int(deployment.get("task_timeout_s", 60))
    worker_startup_delay_s = float(deployment.get("worker_startup_delay_s", 1.0))

    kafka_broker = kafka.get("broker", "localhost:9092")
    task_topic = kafka.get("task_topic", "tasks")
    result_topic = kafka.get("result_topic", "results")
    worker_group = kafka.get("worker_group", "worker-group")
    orchestrator_group = kafka.get("orchestrator_group", "orchestrator-group")

    return {
        "default_entry_point": os.environ.get("DEFAULT_ENTRY_POINT", default_entry_point),
        "default_model": os.environ.get("DEFAULT_MODEL", default_model),
        "logical_instances": _env_int("LOGICAL_INSTANCES", logical_instances),
        "physical_instances_per_logical": _env_int(
            "PHYSICAL_INSTANCES_PER_LOGICAL", physical_instances_per_logical
        ),
        "task_timeout_s": _env_int("TASK_TIMEOUT_S", task_timeout_s),
        "worker_startup_delay_s": _env_float("WORKER_STARTUP_DELAY_S", worker_startup_delay_s),
        "kafka_broker": os.environ.get("KAFKA_BROKER", kafka_broker),
        "task_topic": os.environ.get("TASK_TOPIC", task_topic),
        "result_topic": os.environ.get("RESULT_TOPIC", result_topic),
        "worker_group": os.environ.get("WORKER_GROUP", worker_group),
        "orchestrator_group": os.environ.get("ORCHESTRATOR_GROUP", orchestrator_group),
    }


def _resolve_app_yaml(app_id: str) -> Dict[str, Any]:
    central_path = os.path.join(REPO_ROOT, "config", "application", f"{app_id}.yaml")
    local_path = os.path.join(REPO_ROOT, "apps", app_id, "app.yaml")

    cfg = _read_yaml_file(central_path)
    if not cfg:
        cfg = _read_yaml_file(local_path)
    return cfg.get("app", cfg)


def _normalize_env_var_name(raw_name: str) -> str:
    candidate = re.sub(r"[^A-Za-z0-9_]", "_", (raw_name or "").strip()).upper()
    if not candidate:
        return ""
    if candidate[0].isdigit():
        return f"APP_{candidate}"
    return candidate


def _coerce_env_value(raw_value: Any) -> str:
    if raw_value is None:
        return ""
    if isinstance(raw_value, str):
        return raw_value.strip()
    return str(raw_value).strip()


def _extract_runtime_env(app_cfg: Dict[str, Any]) -> Dict[str, str]:
    """
    Resolve app-scoped runtime environment from config.

    Supported patterns:
    - app.runtime_env: { ENV_NAME: value }
    - app.api_keys: { provider_or_env_name: value }
      - provider key "gemini" -> GEMINI_API_KEY
      - env key "OPENAI_API_KEY" -> OPENAI_API_KEY
    - legacy compatibility fields:
      - gemini_api_key_env / gemini_api_key -> GEMINI_API_KEY
      - gemini_model -> GEMINI_MODEL
    """
    runtime_env: Dict[str, str] = {}

    # Generic explicit env mapping.
    configured_runtime_env = app_cfg.get("runtime_env", {})
    if isinstance(configured_runtime_env, dict):
        for raw_name, raw_value in configured_runtime_env.items():
            env_name = _normalize_env_var_name(str(raw_name))
            env_value = _coerce_env_value(raw_value)
            if env_name and env_value:
                runtime_env[env_name] = env_value

    # Generic API keys mapping.
    configured_api_keys = app_cfg.get("api_keys", {})
    if isinstance(configured_api_keys, dict):
        for raw_name, raw_value in configured_api_keys.items():
            env_value = _coerce_env_value(raw_value)
            if not env_value:
                continue

            normalized = _normalize_env_var_name(str(raw_name))
            if not normalized:
                continue

            if normalized.endswith("_API_KEY"):
                env_name = normalized
            else:
                env_name = f"{normalized}_API_KEY"
            runtime_env[env_name] = env_value

    # Backward compatibility with existing app yaml fields.
    legacy_env_aliases = {
        "gemini_api_key_env": "GEMINI_API_KEY",
        "gemini_api_key": "GEMINI_API_KEY",
        "gemini_api": "GEMINI_API_KEY",
        "openai_api_key": "OPENAI_API_KEY",
        "openai_api": "OPENAI_API_KEY",
        "anthropic_api_key": "ANTHROPIC_API_KEY",
        "anthropic_api": "ANTHROPIC_API_KEY",
        "cohere_api_key": "COHERE_API_KEY",
        "cohere_api": "COHERE_API_KEY",
        "groq_api_key": "GROQ_API_KEY",
        "groq_api": "GROQ_API_KEY",
    }
    for cfg_key, env_name in legacy_env_aliases.items():
        env_value = _coerce_env_value(app_cfg.get(cfg_key))
        if env_value:
            runtime_env[env_name] = env_value

    gemini_model = _coerce_env_value(app_cfg.get("gemini_model"))
    if gemini_model:
        runtime_env["GEMINI_MODEL"] = gemini_model

    return runtime_env


def resolve_app_runtime_env(app_id: str) -> Dict[str, str]:
    app_cfg = _resolve_app_yaml(app_id)
    return _extract_runtime_env(app_cfg)


def resolve_app_runtime_env_keys(app_id: str) -> List[str]:
    return sorted(resolve_app_runtime_env(app_id).keys())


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
