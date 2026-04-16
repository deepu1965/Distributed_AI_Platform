#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${REPO_ROOT}/infra/docker-compose.yml"

INSTALL_OS_PACKAGES="true"
INSTALL_DOCKER="true"
INSTALL_PROJECT_DEPS="true"
PACKAGE_APPS="true"
START_PLATFORM="true"
INCLUDE_UPLOAD_UI="false"
BUILD_IMAGES="true"
PYTHON_BIN="python3"
VENV_DIR=".venv"

APP_SERVICES=(zookeeper kafka master worker_1 worker_2 worker_3)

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
      --skip-os-packages)
        INSTALL_OS_PACKAGES="false"
        shift
        ;;
      --skip-docker)
        INSTALL_DOCKER="false"
        shift
        ;;
      --skip-project-deps)
        INSTALL_PROJECT_DEPS="false"
        shift
        ;;
      --skip-package-apps)
        PACKAGE_APPS="false"
        shift
        ;;
      --skip-platform-start)
        START_PLATFORM="false"
        shift
        ;;
      --with-upload-ui)
        INCLUDE_UPLOAD_UI="true"
        shift
        ;;
      --no-build)
        BUILD_IMAGES="false"
        shift
        ;;
      --python)
        PYTHON_BIN="$2"
        shift 2
        ;;
      --venv-dir)
        VENV_DIR="$2"
        shift 2
        ;;
      -h|--help)
        cat <<'EOF'
Usage: bash system/scripts/bootstrap_linux.sh [options]

Options:
  --skip-os-packages    Skip OS package installation
  --skip-docker         Skip Docker installation
  --skip-project-deps   Skip venv creation and requirements install
  --skip-package-apps   Skip executable packaging step
  --skip-platform-start Skip docker compose startup (kafka/master/workers)
  --with-upload-ui      Also start upload_api service (profile upload-ui)
  --no-build            Start docker services without image rebuild
  --python <binary>     Python binary to use (default: python3)
  --venv-dir <dir>      Virtual env directory (default: .venv)
  -h, --help            Show this help

Environment Variables:
  Set before running infrastructure:
  - GEMINI_API_KEY      Google Generative AI API key
  - GEMINI_MODEL        Model to use (default: gemini-2.5-flash-lite)
  - KAFKA_BROKER        Kafka broker address (default: localhost:9092)
  - TASK_TOPIC          Kafka task topic (default: tasks)
  - RESULT_TOPIC        Kafka result topic (default: results)
  - WORKER_GROUP        Kafka worker group (default: worker-group)
  - ORCHESTRATOR_GROUP  Kafka orchestrator group (default: orchestrator-group)

Infrastructure:
  After bootstrap, start services with:
  $ docker compose -f infra/docker-compose.yml up -d

  Stop services with:
  $ docker compose -f infra/docker-compose.yml down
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

docker_can_run_without_sudo() {
  docker info >/dev/null 2>&1
}

compose_run() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    if docker_can_run_without_sudo; then
      docker compose "$@"
    else
      run_root docker compose "$@"
    fi
    return
  fi

  if command -v docker-compose >/dev/null 2>&1; then
    if docker_can_run_without_sudo; then
      docker-compose "$@"
    else
      run_root docker-compose "$@"
    fi
    return
  fi

  echo "Docker Compose is not available. Install docker compose plugin or docker-compose." >&2
  exit 1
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

resolve_venv_path() {
  if [[ "${VENV_DIR}" = /* ]]; then
    echo "${VENV_DIR}"
  else
    echo "${REPO_ROOT}/${VENV_DIR}"
  fi
}

setup_python_env() {
  if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    echo "Python binary '${PYTHON_BIN}' not found." >&2
    exit 1
  fi

  local venv_path
  venv_path="$(resolve_venv_path)"

  cd "${REPO_ROOT}"
  if [[ ! -f "requirements.txt" ]]; then
    log "No requirements.txt in repo root, skipping project dependency install."
    return
  fi

  if [[ ! -d "${venv_path}" ]]; then
    log "Creating virtual environment at ${venv_path}"
    "${PYTHON_BIN}" -m venv "${venv_path}"
  fi

  log "Upgrading pip/setuptools/wheel in ${venv_path}"
  "${venv_path}/bin/python" -m pip install --upgrade pip setuptools wheel

  log "Installing root requirements.txt"
  "${venv_path}/bin/pip" install -r requirements.txt

  if [[ -f "apps/ex/requirements.txt" ]]; then
    log "Installing apps/ex requirements"
    "${venv_path}/bin/pip" install -r apps/ex/requirements.txt
  fi

  log "Environment ready. Activate with: source ${venv_path}/bin/activate"
}

package_apps() {
  local venv_path
  venv_path="$(resolve_venv_path)"

  if [[ ! -x "${venv_path}/bin/python" ]]; then
    log "Skipping packaging: Python environment not found at ${venv_path}"
    return
  fi

  log "Packaging all discovered apps into dist/"
  "${venv_path}/bin/python" "${REPO_ROOT}/system/scripts/build_and_run_apps.py" --skip-run
}

start_platform() {
  local services=("${APP_SERVICES[@]}")
  local compose_args=(-f "${COMPOSE_FILE}")
  local up_args=()

  if [[ "${INCLUDE_UPLOAD_UI}" == "true" ]]; then
    compose_args+=(--profile upload-ui)
    services+=(upload_api)
  fi

  up_args=("${compose_args[@]}" up)
  if [[ "${BUILD_IMAGES}" == "true" ]]; then
    up_args+=(--build)
  fi
  up_args+=(-d)
  up_args+=("${services[@]}")

  log "Starting platform services: ${services[*]}"
  if ! compose_run "${up_args[@]}"; then
    log "Initial compose startup failed. Attempting cleanup and one retry..."
    compose_run -f "${COMPOSE_FILE}" down --remove-orphans || true
    compose_run "${up_args[@]}"
  fi

  log "Current service status"
  compose_run -f "${COMPOSE_FILE}" ps
}

print_next_steps() {
  local venv_path
  venv_path="$(resolve_venv_path)"

  log "Starting Platform Lifecycle Manager (PLM) daemon..."
  nohup "${venv_path}/bin/python" "${REPO_ROOT}/system/scripts/plm.py" > /dev/null 2>&1 &

  cat <<EOF

Bootstrap complete.

Next commands:
  source ${venv_path}/bin/activate

Service URLs:
  Master API:    http://localhost:8000
  Upload API/UI: http://localhost:8001 (only if started with --with-upload-ui)

Platform Lifecycle Manager (PLM) is running in the background.
Check PLM logs: tail -f system/scripts/plm.log
Stop PLM: kill \$(cat system/scripts/plm.pid) (if running)

Useful docker commands:
  docker compose -f infra/docker-compose.yml ps
  docker compose -f infra/docker-compose.yml down
EOF
}

main() {
  parse_args "$@"

  if [[ "${INSTALL_OS_PACKAGES}" == "true" || "${INSTALL_DOCKER}" == "true" ]]; then
    require_sudo
  fi

  log "Repository root: ${REPO_ROOT}"

  if [[ "${INSTALL_OS_PACKAGES}" == "true" ]]; then
    local pkg_mgr
    pkg_mgr="$(detect_pkg_manager)"
    log "Detected package manager: ${pkg_mgr}"
    log "Installing base OS packages..."
    install_base_packages "$pkg_mgr"
  else
    log "Skipping OS package installation"
  fi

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

  if [[ "${PACKAGE_APPS}" == "true" ]]; then
    package_apps
  else
    log "Skipping app packaging"
  fi

  if [[ "${START_PLATFORM}" == "true" ]]; then
    start_platform
  else
    log "Skipping platform startup"
  fi

  print_next_steps
}

main "$@"
