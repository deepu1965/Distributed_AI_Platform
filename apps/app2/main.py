import os
import sys
from typing import Dict

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.sdk.platform_sdk import AgentApp

try:
    from google import genai
except Exception:
    genai = None

app = AgentApp()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")


RUNBOOKS: Dict[str, str] = {
    "high": (
        "1) Create incident bridge and assign incident commander. "
        "2) Stabilize service with rollback or traffic shaping. "
        "3) Send customer updates every 15 minutes."
    ),
    "medium": (
        "1) Assign owner and build timeline. "
        "2) Validate blast radius and impacted tenants. "
        "3) Send hourly updates."
    ),
    "low": (
        "1) Capture logs and issue details. "
        "2) Add fix to sprint queue. "
        "3) Notify reporter on resolution."
    ),
}


def _gemini_generate(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or genai is None:
        return (
            "[Fallback model response] Gemini SDK or GEMINI_API_KEY is not configured. "
            f"Prompt excerpt: {prompt[:180]}"
        )

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
        if getattr(response, "text", None):
            return response.text
        return str(response)
    except Exception as exc:
        return f"[Gemini error fallback] {exc}"


@app.tool("draft_response")
def draft_response_tool(instructions: str) -> str:
    return _gemini_generate(instructions)


@app.agent("incident_triage_app")
class IncidentTriageApp:
    def run(self, input_data: str) -> str:
        classify_prompt = (
            "Classify this incident as HIGH, MEDIUM, or LOW severity. "
            "Return only one word.\n\n"
            f"Incident: {input_data}"
        )
        severity_raw = _gemini_generate(classify_prompt).strip().lower()
        if "high" in severity_raw:
            severity = "high"
        elif "medium" in severity_raw:
            severity = "medium"
        else:
            severity = "low"

        runbook = RUNBOOKS[severity]
        response_prompt = (
            "You are an incident response coordinator node. "
            "Draft:\n"
            "1) an internal action checklist\n"
            "2) a customer-facing status update\n"
            "Be concise and operational.\n\n"
            f"Incident: {input_data}\n"
            f"Severity: {severity.upper()}\n"
            f"Runbook:\n{runbook}"
        )
        draft = app.get_tool("draft_response")(response_prompt)

        return (
            "=== Application: Incident Triage App ===\n"
            f"Model: {MODEL_NAME}\n"
            f"Severity: {severity.upper()}\n\n"
            f"[Runbook]\n{runbook}\n\n"
            f"[Output]\n{draft}"
        )


@app.agent("responder")
class ResponderAlias:
    def run(self, input_data: str) -> str:
        return app.get_agent("incident_triage_app").run(input_data)
