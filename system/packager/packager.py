#!/usr/bin/env python3
# system/packager/packager.py
# TEAM 2 OWNS THIS FILE
# ─────────────────────────────────────────────
# Packages an app directory into a deployable bundle.
#
# Usage:
#   python system/packager/packager.py --app-id app1
#
# Output:
#   dist/<app_id>_bundle.zip   ← zipped app contents
#   dist/<app_id>_manifest.json    ← metadata for the loader
# ─────────────────────────────────────────────

import argparse
import json
import os
import sys
import time
import zipfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── Core logic ───────────────────────────────

def read_app_yaml(app_id):
    """Read and parse <app_id>.yaml from config/application."""
    yaml_path = os.path.join(REPO_ROOT, "config", "application", f"{app_id}.yaml")

    if not os.path.exists(yaml_path):
        print(f"[Packager] ERROR: {yaml_path} not found.")
        sys.exit(1)

    # Try PyYAML first (preferred)
    try:
        import yaml
        with open(yaml_path, "r") as f:
            data = yaml.safe_load(f)
        print(f"[Packager] Parsed {yaml_path} (PyYAML)")
        return data
    except ImportError:
        pass

    # Fallback: simple line-by-line key: value parser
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
    app_data = raw_config.get("app", raw_config)  # Handle nested 'app' section
    manifest = {}

    manifest["app_id"] = app_id
    manifest["name"] = app_data.get("name", f"{app_id}-app")

    entry_point = app_data.get("entry_point") or app_data.get("entrypoint")
    if not entry_point:
        print("[Packager] ERROR: config must have 'entry_point' field.")
        sys.exit(1)
    manifest["entry_point"] = entry_point

    # runtime
    manifest["runtime"] = app_data.get("runtime", "python")

    # packaging metadata
    manifest["packaged_at"] = time.time()

    return manifest


def create_bundle_zip(app_dir, output_path):
    """Zip the entire app directory into a bundle."""
    if not os.path.isdir(app_dir):
        print(f"[Packager] ERROR: App directory '{app_dir}' does not exist.")
        sys.exit(1)

    count = 0
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(app_dir):
            # Skip hidden dirs and __pycache__
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]

            for filename in files:
                if filename.endswith(".pyc") or filename.startswith("."):
                    continue

                filepath = os.path.join(root, filename)
                arcname = os.path.relpath(filepath, app_dir)
                zf.write(filepath, arcname)
                count += 1

    return count


def package(app_id):
    """Main packaging pipeline."""
    print("=" * 50)
    print("  Distributed Agent Platform — Packager")
    print("=" * 50)

    app_dir = os.path.join(REPO_ROOT, "apps", app_id)

    # Step 1: Read config
    print(f"\n[1/3] Reading config for '{app_id}'...")
    raw_config = read_app_yaml(app_id)

    # Step 2: Normalize manifest
    print("[2/3] Building manifest...")
    manifest = normalize_manifest(raw_config, app_id)

    # Step 3: Create output directory
    output_dir = os.path.join(REPO_ROOT, "dist")
    os.makedirs(output_dir, exist_ok=True)

    # Step 4: Create zip bundle
    bundle_name = f"{app_id}_bundle.zip"
    bundle_path = os.path.join(output_dir, bundle_name)
    print(f"[3/3] Creating bundle → {bundle_path}")
    file_count = create_bundle_zip(app_dir, bundle_path)
    bundle_size = os.path.getsize(bundle_path)

    # Step 5: Write manifest
    manifest_name = f"{app_id}_manifest.json"
    manifest_path = os.path.join(output_dir, manifest_name)
    manifest["bundle_path"] = bundle_path
    manifest["bundle_size_bytes"] = bundle_size
    manifest["file_count"] = file_count

    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    # Summary
    print(f"\n{'─' * 50}")
    print(f"  ✅ Packaging complete!")
    print(f"  Bundle  : {bundle_path} ({bundle_size} bytes, {file_count} files)")
    print(f"  Manifest: {manifest_path}")
    print(f"{'─' * 50}")

    return bundle_path, manifest_path


# ── CLI entrypoint ───────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Package an app directory into a deployable bundle."
    )
    parser.add_argument(
        "--app-id",
        required=True,
        help="The app ID to package (e.g., app1, app2)"
    )
    args = parser.parse_args()

    package(args.app_id)
