#!/usr/bin/env python3
import argparse
import os
import subprocess
import sys
import time
import shutil
from glob import glob

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, ROOT)

from system.runtime.deployment import resolve_app_deployment, resolve_platform_runtime


def _docker_compose_cmd():
    if shutil.which("docker"):
        probe = subprocess.run(
            ["docker", "compose", "version"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if probe.returncode == 0:
            return ["docker", "compose"]

    if shutil.which("docker-compose"):
        return ["docker-compose"]

    raise RuntimeError(
        "Neither 'docker compose' plugin nor 'docker-compose' binary is available."
    )


def _launch_background(title, cmd):
    logs_dir = os.path.join(ROOT, "dist", "logs")
    os.makedirs(logs_dir, exist_ok=True)
    log_file = os.path.join(logs_dir, f"{title.lower().replace(' ', '_')}.log")
    with open(log_file, "a", encoding="utf-8") as lf:
        subprocess.Popen(
            ["bash", "-lc", f"cd '{ROOT}' && {cmd}"],
            stdout=lf,
            stderr=subprocess.STDOUT,
        )
    print(f"      Started {title} in background. Logs: {log_file}")


def run_in_new_terminal(title, cmd):
    full_cmd = f"cd {ROOT} && {cmd}"
    if sys.platform == "linux":
        if shutil.which("gnome-terminal"):
            subprocess.Popen([
                "gnome-terminal",
                "--title",
                title,
                "--",
                "bash",
                "-c",
                f"{full_cmd}; exec bash",
            ])
            return

        if shutil.which("x-terminal-emulator"):
            subprocess.Popen([
                "x-terminal-emulator",
                "-T",
                title,
                "-e",
                f"bash -c \"{full_cmd}; exec bash\"",
            ])
            return

        _launch_background(title, cmd)
    elif sys.platform == "darwin":
        subprocess.Popen([
            "osascript",
            "-e",
            f'tell app "Terminal" to do script "cd {ROOT} && {cmd}"',
        ])
    else:
        subprocess.Popen(["start", "cmd", "/k", full_cmd], shell=True)


def _discover_apps():
    app_ids = set()
    for cfg in glob(os.path.join(ROOT, "config", "application", "*.yaml")):
        app_ids.add(os.path.splitext(os.path.basename(cfg))[0])
    for cfg in glob(os.path.join(ROOT, "apps", "*", "app.yaml")):
        app_ids.add(os.path.basename(os.path.dirname(cfg)))
    return sorted(app_ids)


def _resolve_worker_count():
    runtime_cfg = resolve_platform_runtime()
    app_ids = _discover_apps()
    if not app_ids:
        return runtime_cfg["logical_instances"] * runtime_cfg["physical_instances_per_logical"]

    total = 0
    for app_id in app_ids:
        deployment = resolve_app_deployment(app_id)
        for logical_instance in deployment["logical_instances"]:
            total += int(logical_instance.get("physical_instances", 1))
    return max(total, 1)


def _compose_up(build: bool):
    compose_cmd = _docker_compose_cmd()
    cmd = [*compose_cmd, "-f", "infra/docker-compose.yml", "up"]
    if build:
        cmd.append("--build")
    cmd.append("-d")
    subprocess.run(cmd, cwd=ROOT, check=True)


def _compose_down():
    compose_cmd = _docker_compose_cmd()
    subprocess.run([
        *compose_cmd,
        "-f",
        "infra/docker-compose.yml",
        "down",
    ], cwd=ROOT, check=True)


def _compose_ps():
    compose_cmd = _docker_compose_cmd()
    subprocess.run([
        *compose_cmd,
        "-f",
        "infra/docker-compose.yml",
        "ps",
    ], cwd=ROOT, check=True)


def _print_access_summary():
    print("\nAccess endpoints:")
    print("  - Master API   : http://localhost:8000")
    print("  - Upload UI/API: http://localhost:8001")
    print("\nUpload + package + run flow:")
    print("  1) Open http://localhost:8001")
    print("  2) Upload app zip with 'Package executable after upload' enabled")
    print("  3) Run app from the same UI or call POST /run-app")


def launch_docker(build: bool):
    print("=" * 50)
    print("  Distributed Agent Platform - Docker Launcher")
    print("=" * 50)

    print("\n[1/2] Starting full docker stack...")
    _compose_up(build=build)

    print("[2/2] Current container status...")
    _compose_ps()
    _print_access_summary()


def launch_local():
    print("=" * 50)
    print("  Distributed Agent Platform - Local Launcher")
    print("=" * 50)

    runtime_cfg = resolve_platform_runtime()
    startup_delay_s = runtime_cfg["worker_startup_delay_s"]
    worker_count = _resolve_worker_count()

    print("\n[1/4] Starting Kafka infra only...")
    compose_cmd = _docker_compose_cmd()
    subprocess.run([
        *compose_cmd,
        "-f",
        "infra/docker-compose.yml",
        "up",
        "-d",
        "zookeeper",
        "kafka",
    ], cwd=ROOT, check=True)
    print("      Waiting 8s for Kafka to be ready...")
    time.sleep(8)

    print(f"[2/4] Starting workers from deployment model: {worker_count} process(es)...")
    for worker_idx in range(worker_count):
        label = worker_idx + 1
        run_in_new_terminal(f"Worker-{label}", "python system/worker/worker.py")
        time.sleep(startup_delay_s)

    print("\n[3/4] Starting Master Node...")
    run_in_new_terminal("Master", "uvicorn system.orchestrator.master:app --host 0.0.0.0 --port 8000")

    print("\n[4/4] Starting Upload API...")
    run_in_new_terminal("Upload-API", "uvicorn system.scripts.upload_api:app --host 0.0.0.0 --port 8001")
    _print_access_summary()


def main():
    parser = argparse.ArgumentParser(description="Launch distributed platform in docker or local mode")
    parser.add_argument(
        "--mode",
        choices=["docker", "local"],
        default="docker",
        help="Launch mode. docker starts full stack in containers; local starts python workers/master and docker Kafka.",
    )
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="Skip docker image rebuild in docker mode.",
    )
    parser.add_argument(
        "--down",
        action="store_true",
        help="Stop docker stack and exit.",
    )
    args = parser.parse_args()

    if args.down:
        _compose_down()
        print("Docker stack stopped.")
        return

    if args.mode == "docker":
        launch_docker(build=not args.no_build)
    else:
        launch_local()


if __name__ == "__main__":
    main()
