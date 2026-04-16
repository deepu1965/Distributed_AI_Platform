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

  # Install app3-specific requirements if present
  if [[ -f "apps/app3/requirements.txt" ]]; then
    log "Installing app3 requirements"
    venv/bin/pip install -r apps/app3/requirements.txt
  fi

  log "Environment ready. Activate with: source venv/bin/activate"
}

validate_environment() {
  log "Validating environment setup..."
  
  local missing_env_vars=()
  
  # Check critical environment variables for infrastructure
  if [[ -z "${GEMINI_API_KEY:-}" ]]; then
    missing_env_vars+=("GEMINI_API_KEY")
  fi
  
  if [[ ${#missing_env_vars[@]} -gt 0 ]]; then
    log "⚠ Warning: Missing environment variables:"
    for var in "${missing_env_vars[@]}"; do
      log "  - $var"
    done
    log "These are required for infrastructure at $(docker compose -f infra/docker-compose.yml config 2>/dev/null | head -n 1 || echo 'infra/docker-compose.yml')"
  fi
  
  # Validate Docker installation
  if [[ "${INSTALL_DOCKER}" == "true" ]]; then
    if ! command -v docker >/dev/null 2>&1; then
      log "✗ Docker not installed"
      return 1
    fi
    log "✓ Docker installed"
    
    if ! docker compose version >/dev/null 2>&1 && ! command -v docker-compose >/dev/null 2>&1; then
      log "✗ Docker Compose not available"
      return 1
    fi
    log "✓ Docker Compose available"
  fi
  
  # Validate virtual environment
  if [[ "${INSTALL_PROJECT_DEPS}" == "true" ]]; then
    if [[ ! -d "${REPO_ROOT}/venv" ]]; then
      log "✗ Virtual environment not found"
      return 1
    fi
    
    if [[ ! -f "${REPO_ROOT}/venv/bin/python" ]]; then
      log "✗ Virtual environment Python executable not found"
      return 1
    fi
    log "✓ Virtual environment ready"
  fi
  
  log "Environment validation complete!"
  return 0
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

  log "Validating environment..."
  validate_environment
  
  cat <<'EOF'

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
BOOTSTRAP COMPLETE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Next Steps:

1. Activate Python environment:
   source venv/bin/activate

2. Configure environment variables:
   export GEMINI_API_KEY="your-api-key"
   export GEMINI_MODEL="gemini-2.5-flash-lite"

3. Start infrastructure services (Kafka + Zookeeper):
   docker compose -f infra/docker-compose.yml up -d

4. Verify Kafka is running:
   docker compose -f infra/docker-compose.yml ps

5. Review application configs in: config/application/

6. Build and run applications:
   python system/scripts/build_and_run_apps.py --help

7. Launch system (if using Docker-based orchestration):
   python system/scripts/launch.py --help

For more information, see:
  - README.md (project overview)
  - docs/docker_runtime_guide.md (runtime documentation)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
EOF
}

main "$@"
