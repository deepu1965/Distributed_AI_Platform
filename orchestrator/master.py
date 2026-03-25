import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from system.orchestrator.master import main, send_task, wait_for_result


if __name__ == "__main__":
    main()
