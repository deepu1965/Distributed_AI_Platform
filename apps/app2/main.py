import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.sdk.platform_sdk import AgentApp
from apps.app2.agents import register_app2

app = AgentApp()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")

register_app2(app, MODEL_NAME)

if __name__ == "__main__":
    app.run_cli()
