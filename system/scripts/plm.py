#!/usr/bin/env python3
"""
Platform Lifecycle Manager (PLM) Daemon

Monitors and manages Docker Compose services with dependency-aware restarts
and graceful teardown. Logs all events to stdout and plm.log.

Dependency hierarchy: Zookeeper -> Kafka -> Master -> Workers
"""

import subprocess
import logging
import time
import signal
import socket
import sys
import os

# Configuration
COMPOSE_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'infra', 'docker-compose.yml')
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG_FILE = os.path.join(REPO_ROOT, 'plm.log')

# Services in dependency order
SERVICES = ['zookeeper', 'kafka', 'master', 'worker_1', 'worker_2', 'worker_3']
WORKERS = ['worker_1', 'worker_2', 'worker_3']

# Ports for health checks
PORTS = {
    'zookeeper': 2181,
    'kafka': 9092,
    'master': 8000,
}

# Global flag for shutdown
shutdown_requested = False

# Setup logging
def setup_logging():
    logger = logging.getLogger('plm')
    logger.setLevel(logging.INFO)

    # Formatter
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # File handler
    file_handler = logging.FileHandler(LOG_FILE)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger

logger = setup_logging()

def run_command(cmd, cwd=REPO_ROOT):
    """Run a shell command and return (success, output, error)."""
    try:
        result = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=30)
        return result.returncode == 0, result.stdout.strip(), result.stderr.strip()
    except subprocess.TimeoutExpired:
        return False, '', 'Command timed out'

def is_port_open(host, port):
    """Check if a port is open on localhost."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            result = sock.connect_ex((host, port))
            return result == 0
    except:
        return False

def check_service_health(service):
    """Check if a service is healthy."""
    if service in PORTS:
        port = PORTS[service]
        healthy = is_port_open('localhost', port)
        if not healthy:
            logger.warning(f"Service {service} port {port} is not responding")
        return healthy
    else:
        # For workers, check if running via docker compose ps
        success, stdout, stderr = run_command(f"docker compose -f {COMPOSE_FILE} ps {service}")
        if success:
            # Check if the service is "Up"
            lines = stdout.split('\n')
            for line in lines[1:]:  # Skip header
                if service in line and 'Up' in line:
                    return True
        logger.warning(f"Service {service} is not running: {stderr}")
        return False

def restart_service(service):
    """Restart a service and wait for it to become healthy."""
    logger.info(f"Restarting service: {service}")
    success, stdout, stderr = run_command(f"docker compose -f {COMPOSE_FILE} restart {service}")
    if not success:
        logger.error(f"Failed to restart {service}: {stderr}")
        return False

    # Wait for health
    max_wait = 60  # seconds
    for i in range(max_wait):
        if check_service_health(service):
            logger.info(f"Service {service} is now healthy")
            return True
        time.sleep(1)
    logger.error(f"Service {service} did not become healthy within {max_wait}s")
    return False

def graceful_shutdown():
    """Shutdown services in reverse dependency order."""
    logger.info("Initiating graceful shutdown...")

    # Workers first with 60s timeout
    for worker in WORKERS:
        logger.info(f"Stopping worker {worker} with 60s timeout")
        run_command(f"docker compose -f {COMPOSE_FILE} stop -t 60 {worker}")

    # Then Master
    logger.info("Stopping master")
    run_command(f"docker compose -f {COMPOSE_FILE} stop master")

    # Then Kafka
    logger.info("Stopping kafka")
    run_command(f"docker compose -f {COMPOSE_FILE} stop kafka")

    # Finally Zookeeper
    logger.info("Stopping zookeeper")
    run_command(f"docker compose -f {COMPOSE_FILE} stop zookeeper")

    # Remove PID file
    pid_file = os.path.join(os.path.dirname(__file__), 'plm.pid')
    try:
        os.remove(pid_file)
    except FileNotFoundError:
        pass

    logger.info("Shutdown complete")

def signal_handler(signum, frame):
    """Handle shutdown signals."""
    global shutdown_requested
    logger.info(f"Received signal {signum}, requesting shutdown")
    shutdown_requested = True

def main():
    # Setup signal handlers
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    # Write PID file
    pid_file = os.path.join(os.path.dirname(__file__), 'plm.pid')
    with open(pid_file, 'w') as f:
        f.write(str(os.getpid()))

    logger.info("PLM daemon starting...")

    while not shutdown_requested:
        # Check services in dependency order
        kafka_healthy = False
        for service in SERVICES:
            if shutdown_requested:
                break

            if service == 'kafka':
                kafka_healthy = check_service_health(service)
                if not kafka_healthy:
                    if restart_service(service):
                        kafka_healthy = True
                    else:
                        logger.error("Kafka restart failed, skipping dependent services")
                        break
            elif service in ['master'] + WORKERS:
                # Only check/restart if Kafka is healthy
                if not kafka_healthy:
                    logger.info(f"Skipping {service} check - Kafka not healthy")
                    continue

                if not check_service_health(service):
                    restart_service(service)
            else:
                # Zookeeper
                if not check_service_health(service):
                    restart_service(service)

        if not shutdown_requested:
            time.sleep(10)  # Check every 10 seconds

    graceful_shutdown()

if __name__ == '__main__':
    main()
