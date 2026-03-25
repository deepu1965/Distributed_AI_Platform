#!/usr/bin/env python3
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_in_new_terminal(title, cmd):
    full_cmd = f"cd {ROOT} && {cmd}"
    if sys.platform == "linux":
        subprocess.Popen([
            "gnome-terminal",
            "--title",
            title,
            "--",
            "bash",
            "-c",
            f"{full_cmd}; exec bash",
        ])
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
    subprocess.run([
        "docker",
        "compose",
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
        "To stop Kafka: docker compose -f infra/docker-compose.yml down"
    )


if __name__ == "__main__":
    main()
