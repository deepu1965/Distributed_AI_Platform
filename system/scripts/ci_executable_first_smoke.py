#!/usr/bin/env python3
"""CI smoke checks for executable-first worker behavior."""

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER_PATH = REPO_ROOT / "system" / "worker" / "worker.py"
BOOTSTRAP_PATH = REPO_ROOT / "system" / "scripts" / "bootstrap_linux.sh"


def require(condition: bool, message: str) -> None:
    if not condition:
        print(f"[FAIL] {message}")
        raise SystemExit(1)


def check_worker_executable_first() -> None:
    text = WORKER_PATH.read_text(encoding="utf-8")

    require(
        'ALLOW_MAIN_PY_FALLBACK = os.environ.get("ALLOW_MAIN_PY_FALLBACK", "false")' in text,
        "ALLOW_MAIN_PY_FALLBACK should default to false",
    )

    idx_exe = text.find("    if executable_path:\n")
    idx_outer_fallback = text.find("    if ALLOW_MAIN_PY_FALLBACK and main_py_path:\n")
    idx_no_exe_error = text.find("ERROR: No executable found for app")

    require(idx_exe != -1, "execute_task must have executable_path primary branch")
    require(
        idx_outer_fallback != -1,
        "execute_task must have optional outer Python fallback branch",
    )
    require(
        idx_exe < idx_outer_fallback,
        "executable branch must appear before Python fallback branch",
    )
    require(
        idx_no_exe_error != -1,
        "worker must return clear error when executable is missing",
    )


def check_bootstrap_smoke_flags() -> None:
    text = BOOTSTRAP_PATH.read_text(encoding="utf-8")
    required_flags = [
        "--skip-os-packages",
        "--skip-package-apps",
        "--skip-platform-start",
        "--with-upload-ui",
        "--no-build",
    ]
    for flag in required_flags:
        require(flag in text, f"bootstrap should expose {flag}")


def main() -> None:
    check_worker_executable_first()
    check_bootstrap_smoke_flags()
    print("[PASS] Executable-first smoke checks passed")


if __name__ == "__main__":
    main()
