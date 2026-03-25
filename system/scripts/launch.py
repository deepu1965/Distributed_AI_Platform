#!/usr/bin/env python3
import os
import subprocess
import sys
import time
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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


def main():
    print("=" * 50)
    print("  Distributed Agent Platform - Launcher")
    print("=" * 50)

    print("\n[1/4] Starting Kafka...")
    compose_cmd = _docker_compose_cmd()
    subprocess.run([
        *compose_cmd,
        "-f",
        "infra/docker-compose.yml",
        "up",
        "-d",
    ], cwd=ROOT)
    print("      Waiting 8s for Kafka to be ready...")
    time.sleep(8)

    print("[2/4] Starting Worker 1...")
    run_in_new_terminal("Worker-1", "python system/worker/worker.py")
    time.sleep(1)

    print("[3/4] Starting Worker 2...")
    run_in_new_terminal("Worker-2", "python system/worker/worker.py")
    time.sleep(1)

    print("[4/4] Starting Worker 3...")
    run_in_new_terminal("Worker-3", "python system/worker/worker.py")
    time.sleep(2)

    print("\n[5/5] Starting Master Node...")
    run_in_new_terminal("Master", "uvicorn system.orchestrator.master:app --host 0.0.0.0 --port 8000")

    print(
        "\nAll nodes launched.\n"
        f"To stop Kafka: {' '.join(compose_cmd)} -f infra/docker-compose.yml down"
    )


if __name__ == "__main__":
    main()
