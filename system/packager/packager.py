#!/usr/bin/env python3
# system/packager/packager.py
# TEAM 2 OWNS THIS FILE
# ─────────────────────────────────────────────
# Packages an app directory into a standalone executable.
#
# Usage:
#   python system/packager/packager.py --app-id app1
#
# Output:
#   dist/<app_id>_app (or .exe)  ← PyInstaller standalone binary
#   dist/<app_id>_manifest.json  ← metadata for the system
# ─────────────────────────────────────────────

import argparse
import json
import os
import sys
import time
import subprocess
import shutil

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── Core logic ───────────────────────────────

def read_app_yaml(app_id):
    """Read app config from config/application/<app_id>.yaml or apps/<app_id>/app.yaml."""
    candidate_paths = [
        os.path.join(REPO_ROOT, "config", "application", f"{app_id}.yaml"),
        os.path.join(REPO_ROOT, "apps", app_id, "app.yaml"),
    ]

    yaml_path = None
    for path in candidate_paths:
        if os.path.exists(path):
            yaml_path = path
            break

    if not yaml_path:
        print("[Packager] ERROR: No config found. Tried:")
        for path in candidate_paths:
            print(f"  - {path}")
        sys.exit(1)

    try:
        import yaml
        with open(yaml_path, "r") as f:
            data = yaml.safe_load(f)
        print(f"[Packager] Parsed {yaml_path} (PyYAML)")
        return data
    except ImportError:
        pass

    # Fallback parser
    data = {}
    current_section = None
    with open(yaml_path, "r") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            indent = len(line) - len(line.lstrip())

            if stripped.endswith(":") and indent == 0:
                current_section = stripped[:-1]
                data[current_section] = {}
            elif ":" in stripped and indent == 0:
                key, value = stripped.split(":", 1)
                data[key.strip()] = value.strip().strip('"').strip("'")
                current_section = None
            elif ":" in stripped and current_section and indent > 0:
                key, value = stripped.split(":", 1)
                data[current_section][key.strip()] = value.strip().strip('"').strip("'")

    print(f"[Packager] Parsed {yaml_path} (fallback parser)")
    return data

def normalize_manifest(raw_config, app_id):
    """Convert app.yaml fields into the standard manifest schema."""
    app_data = raw_config.get("app", raw_config)
    manifest = {}

    manifest["app_id"] = app_id
    manifest["name"] = app_data.get("name", f"{app_id}-app")

    entry_point = app_data.get("entry_point") or app_data.get("entrypoint")
    if not entry_point:
        print("[Packager] ERROR: config must have 'entry_point' field.")
        sys.exit(1)
    manifest["entry_point"] = entry_point

    # runtime
    manifest["runtime"] = app_data.get("runtime", "executable")

    deployment = app_data.get("deployment", {})
    manifest["deployment"] = {
        "logical_instances": deployment.get(
            "logical_instances",
            [{"id": "default", "default_agent": app_data.get("default_agent", "planner"), "physical_instances": 1}],
        )
    }
    manifest["packaged_at"] = time.time()

    return manifest
def _collect_app_files(app_id):
    """Collect list of all files in the app directory for manifest."""
    app_root = os.path.join(REPO_ROOT, "apps", app_id)
    files = []
    for dirpath, _dirnames, filenames in os.walk(app_root):
        for fname in filenames:
            if fname.endswith((".pyc", ".pyo")) or "__pycache__" in dirpath:
                continue
            rel = os.path.relpath(os.path.join(dirpath, fname), REPO_ROOT)
            files.append(rel)
    return sorted(files)

def build_executable(app_id, entry_point, output_dir):
    """Run PyInstaller via subprocess on the target file."""
    # Entry point is usually "main:app" - we want the file part, e.g. "main"
    module_name = entry_point.split(":")[0]
    
    app_root = os.path.join(REPO_ROOT, "apps", app_id)
    module_file = os.path.join(app_root, f"{module_name}.py")

    if not os.path.exists(module_file):
        print(f"[Packager] ERROR: Entry point module not found at {module_file}")
        sys.exit(1)

    print(f"[Packager] Running PyInstaller on {module_file}...")
    
    executable_name = f"{app_id}_app"
    
    # Run PyInstaller
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--name", executable_name,
        "--hidden-import", "google.genai",
        "--distpath", output_dir,
        "--workpath", os.path.join(output_dir, "build"),
        "--specpath", output_dir,
        module_file
    ]

    # Suppress verbose output from PyInstaller
    subprocess.run(cmd, check=True)
    
    # Cleanup immediate PyInstaller artifacts, leaving only the executable
    spec_file = os.path.join(output_dir, f"{executable_name}.spec")
    if os.path.exists(spec_file):
        os.remove(spec_file)
    
    build_dir = os.path.join(output_dir, "build")
    if os.path.exists(build_dir):
        shutil.rmtree(build_dir)

    # Extension might be .exe on Windows
    binary_path = os.path.join(output_dir, executable_name)
    if os.path.exists(binary_path + ".exe"):
        binary_path += ".exe"

    return binary_path

def package(app_id):
    """Main packaging pipeline."""
    print("=" * 50)
    print("  Distributed Agent Platform — Executable Packager")
    print("=" * 50)

    # Step 1: Read config
    print(f"\n[1/4] Reading config for '{app_id}'...")
    raw_config = read_app_yaml(app_id)

    # Step 2: Normalize manifest
    print("[2/4] Building manifest metadata...")
    manifest = normalize_manifest(raw_config, app_id)

    # Step 3: Create Output Directory
    output_dir = os.path.join(REPO_ROOT, "dist")
    os.makedirs(output_dir, exist_ok=True)

    # Step 4: Build Executable
    print("[3/4] Compiling executable via PyInstaller (this may take a moment)...")
    try:
        binary_path = build_executable(app_id, manifest["entry_point"], output_dir)
        binary_size = os.path.getsize(binary_path)
    except subprocess.CalledProcessError as e:
        print(f"[Packager] PyInstaller build failed: {e}")
        sys.exit(1)

    # Step 5: Write manifest
    print("[4/4] Writing manifest...")
    manifest_name = f"{app_id}_manifest.json"
    manifest_path = os.path.join(output_dir, manifest_name)
    manifest["binary_path"] = binary_path
    manifest["binary_size_bytes"] = binary_size

    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    # Summary
    print(f"\n{'─' * 50}")
    print(f"  ✅ Executable Packaging complete!")
    print(f"  Binary  : {binary_path} ({binary_size} bytes)")
    print(f"  Manifest: {manifest_path}")
    print(f"{'─' * 50}")

    return binary_path, manifest_path

# ── CLI entrypoint ───────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Package an app directory into a standalone executable."
    )
    parser.add_argument(
        "--app-id",
        required=True,
        help="The app ID to package (e.g., app1, app2)"
    )
    args = parser.parse_args()

    package(args.app_id)
