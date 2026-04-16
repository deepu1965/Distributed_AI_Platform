#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Optional, Sequence, List

from kafka import KafkaAdminClient
from kafka.admin import NewTopic

from system.packager.packager import package
from system.runtime.deployment import resolve_platform_runtime
from system.validator.app_validator import validate_app_descriptor


REPO_ROOT = Path(__file__).resolve().parents[2]


def _log(message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}")


def _make_admin_client(broker: str) -> KafkaAdminClient:
    return KafkaAdminClient(
        bootstrap_servers=broker,
        client_id="platform-bootstrap",
        request_timeout_ms=3000,
        api_version_auto_timeout_ms=3000,
    )


def _build_broker_candidates(configured_broker: str) -> List[str]:
    configured = (configured_broker or "").strip()
    candidates: List[str] = [configured] if configured else []

    # Common host-runtime listener for docker compose setup in this repo.
    if configured in {"localhost:9092", "127.0.0.1:9092"}:
        candidates.extend(["localhost:29092", "127.0.0.1:29092"])

    # If the configured value points to the docker service alias, add host fallback.
    if configured.startswith("kafka:"):
        candidates.extend(["localhost:29092", "127.0.0.1:29092"])

    deduped: List[str] = []
    seen = set()
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            deduped.append(candidate)
    return deduped


def wait_for_kafka(
    broker_candidates: Sequence[str],
    retries: int = 10,
    initial_delay_s: float = 1.0,
) -> str:
    delay = initial_delay_s
    last_error: Optional[Exception] = None
    last_broker = ""

    for attempt in range(1, retries + 1):
        for broker in broker_candidates:
            try:
                admin = _make_admin_client(broker)
                try:
                    admin.list_topics()
                finally:
                    admin.close()
                _log(f"Kafka reachable at {broker}")
                return broker
            except Exception as exc:  # pragma: no cover - environment dependent
                last_error = exc
                last_broker = broker
                _log(f"Kafka not ready at {broker} ({attempt}/{retries}): {exc}")

            if attempt < retries:
                time.sleep(delay)
                delay = min(delay * 2, 10.0)

    raise RuntimeError(
        "Kafka unreachable. Tried brokers: "
        f"{', '.join(broker_candidates)}. Last error from {last_broker}: {last_error}. "
        "If using docker compose on host, ensure Kafka is up and reachable on localhost:29092."
    )


def ensure_topics(broker: str, task_topic: str, result_topic: str) -> None:
    admin = _make_admin_client(broker)
    try:
        existing = set(admin.list_topics())
        missing = [topic for topic in [task_topic, result_topic] if topic not in existing]

        if not missing:
            _log("Topics already present")
            return

        new_topics = [NewTopic(name=topic, num_partitions=1, replication_factor=1) for topic in missing]
        admin.create_topics(new_topics)
        _log(f"Created topics: {', '.join(missing)}")
    finally:
        admin.close()


def wait_for_master(master_url: str, timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s
    openapi_url = f"{master_url.rstrip('/')}/openapi.json"

    while time.time() < deadline:
        try:
            with urllib.request.urlopen(openapi_url, timeout=5) as res:
                if res.status == 200:
                    _log(f"Master ready at {master_url}")
                    return
        except Exception:
            pass
        time.sleep(1)

    raise RuntimeError(f"Master did not become ready at {master_url} within {timeout_s}s")


def launch_workers(worker_count: int, broker: str) -> None:
    worker_env = os.environ.copy()
    worker_env["KAFKA_BROKER"] = broker
    for index in range(worker_count):
        subprocess.Popen(
            [sys.executable, "-m", "system.worker.worker"],
            cwd=str(REPO_ROOT),
            env=worker_env,
        )
        _log(f"Started worker {index + 1}/{worker_count}")


def wait_for_worker_group(broker: str, group_id: str, timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s

    while time.time() < deadline:
        try:
            admin = _make_admin_client(broker)
            try:
                descriptions = admin.describe_consumer_groups([group_id])
            finally:
                admin.close()

            if descriptions:
                group = descriptions[0]
                members = len(getattr(group, "members", []) or [])
                state = str(getattr(group, "state", "")).lower()
                if members > 0 or state == "stable":
                    _log(f"Worker group active: {group_id} ({members} member(s))")
                    return
        except Exception:
            pass

        time.sleep(1)

    raise RuntimeError(f"No active workers in consumer group '{group_id}' within {timeout_s}s")


def _find_descriptor_path(app_id: str) -> Optional[Path]:
    candidates = [
        REPO_ROOT / "config" / "application" / f"{app_id}.yaml",
        REPO_ROOT / "apps" / app_id / "app.yaml",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def validate_and_package_app(app_id: str) -> None:
    descriptor_path = _find_descriptor_path(app_id)
    if not descriptor_path:
        raise RuntimeError(f"Descriptor not found for app '{app_id}'")

    report = validate_app_descriptor(str(descriptor_path), expected_app_id=app_id)
    if not report.passed:
        raise RuntimeError(json.dumps(asdict(report), indent=2))

    package(app_id)
    _log(f"Validated and packaged app '{app_id}'")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    cfg = resolve_platform_runtime()

    default_workers = max(
        1,
        int(cfg["logical_instances"]) * int(cfg["physical_instances_per_logical"]),
    )

    parser = argparse.ArgumentParser(
        description="Standalone IAS platform bootstrap with readiness checks",
    )
    parser.add_argument("--workers", type=int, default=default_workers, help="Number of worker processes to launch")
    parser.add_argument("--app-id", help="Optional app id to validate and package")
    parser.add_argument("--master-url", default=os.environ.get("MASTER_API_URL", "http://localhost:8000"), help="Master API URL")
    parser.add_argument("--timeout-s", type=int, default=60, help="Timeout for readiness checks")
    parser.add_argument("--kafka-retries", type=int, default=10, help="Kafka reachability retries")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    cfg = resolve_platform_runtime()

    configured_broker = cfg["kafka_broker"]
    broker_candidates = _build_broker_candidates(configured_broker)
    task_topic = cfg["task_topic"]
    result_topic = cfg["result_topic"]
    worker_group = cfg["worker_group"]

    _log("Bootstrap start")
    broker = wait_for_kafka(broker_candidates, retries=max(1, args.kafka_retries))
    ensure_topics(broker, task_topic, result_topic)
    wait_for_master(args.master_url, timeout_s=max(1, args.timeout_s))
    launch_workers(max(1, args.workers), broker)
    wait_for_worker_group(broker, worker_group, timeout_s=max(1, args.timeout_s))

    if args.app_id:
        validate_and_package_app(args.app_id)

    print("\nPlatform ready")
    print(f"Kafka broker : {broker}")
    print(f"Master URL   : {args.master_url}")
    print(f"Workers      : {max(1, args.workers)}")
    print(f"Worker group : {worker_group}")
    if args.app_id:
        print(f"Packaged app : {args.app_id}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
