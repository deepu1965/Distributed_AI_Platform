#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
from glob import glob

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.packager.packager import normalize_manifest, package, read_app_yaml


def discover_app_ids():
    app_ids = set()

    central_cfg = glob(os.path.join(REPO_ROOT, "config", "application", "*.yaml"))
    for cfg in central_cfg:
        app_ids.add(os.path.splitext(os.path.basename(cfg))[0])

    app_local_cfg = glob(os.path.join(REPO_ROOT, "apps", "*", "app.yaml"))
    for cfg in app_local_cfg:
        app_ids.add(os.path.basename(os.path.dirname(cfg)))

    return sorted(app_ids)


def resolve_default_agent(app_id):
    raw_config = read_app_yaml(app_id)
    app_data = raw_config.get("app", raw_config)
    return app_data.get("default_agent", "planner")


def run_binary(app_id, binary_path, agent, input_text, timeout_s):
    cmd = [binary_path, "--agent", agent, "--input", input_text]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        cwd=REPO_ROOT,
    )
    return result


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Build executables for apps into dist/ and optionally run a smoke test "
            "against each generated binary."
        )
    )
    parser.add_argument(
        "--app-id",
        action="append",
        help="App ID to process. Repeat flag for multiple apps. Defaults to all discovered apps.",
    )
    parser.add_argument(
        "--input",
        default="Health check request for executable runtime",
        help="Input text used for smoke run.",
    )
    parser.add_argument(
        "--skip-run",
        action="store_true",
        help="Only build executables; do not execute them.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=90,
        help="Timeout in seconds for executable smoke run.",
    )
    args = parser.parse_args()

    app_ids = args.app_id if args.app_id else discover_app_ids()
    if not app_ids:
        print("[Runner] No apps found from config/application/*.yaml or apps/*/app.yaml")
        sys.exit(1)

    print("=" * 60)
    print("  Build + Run App Executables")
    print("=" * 60)

    summary = []
    for app_id in app_ids:
        print(f"\n[App: {app_id}] Checking config...")
        raw_cfg = read_app_yaml(app_id)
        manifest = normalize_manifest(raw_cfg, app_id)
        agent = raw_cfg.get("app", raw_cfg).get("default_agent", "planner")

        print(f"[App: {app_id}] Building executable...")
        binary_path, manifest_path = package(app_id)

        run_status = "skipped"
        run_output = ""
        if not args.skip_run:
            print(f"[App: {app_id}] Running executable smoke test...")
            try:
                run_result = run_binary(
                    app_id=app_id,
                    binary_path=binary_path,
                    agent=agent,
                    input_text=args.input,
                    timeout_s=args.timeout,
                )
                if run_result.returncode == 0:
                    run_status = "ok"
                    run_output = run_result.stdout.strip()[:280]
                else:
                    run_status = "error"
                    run_output = (run_result.stderr or run_result.stdout).strip()[:280]
            except subprocess.TimeoutExpired:
                run_status = "timeout"
                run_output = f"Executable timed out after {args.timeout}s"

        summary.append(
            {
                "app_id": app_id,
                "entry_point": manifest["entry_point"],
                "agent": agent,
                "binary_path": binary_path,
                "manifest_path": manifest_path,
                "run_status": run_status,
                "run_output": run_output,
            }
        )

    print(f"\n{'-' * 60}")
    print("Summary")
    for row in summary:
        print(
            f"- {row['app_id']}: build=ok run={row['run_status']} "
            f"binary={row['binary_path']}"
        )
        if row["run_output"]:
            print(f"  output: {row['run_output']}")

    summary_path = os.path.join(REPO_ROOT, "dist", "build_run_summary.json")
    os.makedirs(os.path.dirname(summary_path), exist_ok=True)
    with open(summary_path, "w", encoding="utf-8") as sf:
        json.dump(summary, sf, indent=2)
    print(f"\nSaved summary: {summary_path}")


if __name__ == "__main__":
    main()
