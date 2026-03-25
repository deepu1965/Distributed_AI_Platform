#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INSTALL_DOCKER="true"
INSTALL_PROJECT_DEPS="true"
PYTHON_BIN="python3"

log() {
  echo "[bootstrap] $*"
}

require_sudo() {
  if [[ "${EUID}" -ne 0 ]]; then
    if ! command -v sudo >/dev/null 2>&1; then
      echo "This script needs root privileges. Install sudo or run as root." >&2
      exit 1
    fi
  fi
}

run_root() {
  if [[ "${EUID}" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --skip-docker)
        INSTALL_DOCKER="false"
        shift
        ;;
      --skip-project-deps)
        INSTALL_PROJECT_DEPS="false"
        shift
        ;;
      --python)
        PYTHON_BIN="$2"
        shift 2
        ;;
      -h|--help)
        cat <<'EOF'
Usage: bash system/scripts/bootstrap_linux.sh [options]

Options:
  --skip-docker         Skip Docker installation
  --skip-project-deps   Skip venv creation and requirements install
  --python <binary>     Python binary to use (default: python3)
  -h, --help            Show this help
EOF
        exit 0
        ;;
      *)
        echo "Unknown argument: $1" >&2
        exit 1
        ;;
    esac
  done
}

detect_pkg_manager() {
  if command -v apt-get >/dev/null 2>&1; then
    echo "apt"
    return
  fi
  if command -v dnf >/dev/null 2>&1; then
    echo "dnf"
    return
  fi
  if command -v yum >/dev/null 2>&1; then
    echo "yum"
    return
  fi
  if command -v pacman >/dev/null 2>&1; then
    echo "pacman"
    return
  fi
  echo "unsupported"
}

install_base_packages() {
  local pkg_mgr="$1"
  case "$pkg_mgr" in
    apt)
      run_root apt-get update
      run_root apt-get install -y ca-certificates curl git unzip gnupg lsb-release \
        python3 python3-pip python3-venv python3-dev build-essential
      ;;
    dnf)
      run_root dnf install -y ca-certificates curl git unzip gnupg2 redhat-lsb-core \
        python3 python3-pip python3-devel gcc gcc-c++ make
      ;;
    yum)
      run_root yum install -y ca-certificates curl git unzip gnupg2 redhat-lsb-core \
        python3 python3-pip python3-devel gcc gcc-c++ make
      ;;
    pacman)
      run_root pacman -Sy --noconfirm ca-certificates curl git unzip gnupg \
        python python-pip base-devel
      ;;
    *)
      echo "Unsupported package manager. Install Python3, pip, venv, curl, git manually." >&2
      exit 1
      ;;
  esac
}

install_docker() {
  if command -v docker >/dev/null 2>&1; then
    log "Docker already installed."
  else
    log "Installing Docker using official convenience script..."
    curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
    run_root sh /tmp/get-docker.sh
    rm -f /tmp/get-docker.sh
  fi

  if ! groups "${USER}" | grep -q '\bdocker\b'; then
    log "Adding ${USER} to docker group..."
    run_root usermod -aG docker "${USER}"
    log "Docker group updated. Log out and log in again for group changes to apply."
  fi

  if command -v systemctl >/dev/null 2>&1; then
    run_root systemctl enable docker || true
    run_root systemctl start docker || true
  fi

  if docker compose version >/dev/null 2>&1; then
    log "Docker Compose plugin is available."
  elif command -v docker-compose >/dev/null 2>&1; then
    log "docker-compose binary is available."
  else
    log "Installing docker-compose plugin fallback (apt/dnf/yum only)..."
    local pkg_mgr
    pkg_mgr="$(detect_pkg_manager)"
    case "$pkg_mgr" in
      apt)
        run_root apt-get install -y docker-compose-plugin || true
        ;;
      dnf)
        run_root dnf install -y docker-compose-plugin || true
        ;;
      yum)
        run_root yum install -y docker-compose-plugin || true
        ;;
      *)
        log "Install Docker Compose manually for this distro."
        ;;
    esac
  fi
}

setup_python_env() {
  if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    echo "Python binary '${PYTHON_BIN}' not found." >&2
    exit 1
  fi

  cd "${REPO_ROOT}"
  if [[ ! -f "requirements.txt" ]]; then
    log "No requirements.txt in repo root, skipping project dependency install."
    return
  fi

  if [[ ! -d "venv" ]]; then
    log "Creating virtual environment at ${REPO_ROOT}/venv"
    "${PYTHON_BIN}" -m venv venv
  fi

  log "Upgrading pip/setuptools/wheel in venv"
  venv/bin/python -m pip install --upgrade pip setuptools wheel

  log "Installing root requirements.txt"
  venv/bin/pip install -r requirements.txt

  log "Environment ready. Activate with: source venv/bin/activate"
}

main() {
  parse_args "$@"
  require_sudo

  log "Repository root: ${REPO_ROOT}"
  local pkg_mgr
  pkg_mgr="$(detect_pkg_manager)"
  log "Detected package manager: ${pkg_mgr}"

  log "Installing base OS packages..."
  install_base_packages "$pkg_mgr"

  if [[ "${INSTALL_DOCKER}" == "true" ]]; then
    install_docker
  else
    log "Skipping Docker installation"
  fi

  if [[ "${INSTALL_PROJECT_DEPS}" == "true" ]]; then
    setup_python_env
  else
    log "Skipping project dependency install"
  fi

  log "Bootstrap complete."
}

main "$@"
