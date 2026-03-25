from typing import Dict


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


def normalize_severity(value: str) -> str:
    value_l = (value or "").strip().lower()
    if value_l in {"high", "medium", "low"}:
        return value_l
    return "low"


def get_runbook_for_severity(severity: str) -> str:
    return RUNBOOKS[normalize_severity(severity)]


def build_response_prompt(incident_text: str, severity: str, runbook: str) -> str:
    return (
        "You are an incident response coordinator node. "
        "Draft:\n"
        "1) an internal action checklist\n"
        "2) a customer-facing status update\n"
        "Be concise and operational.\n\n"
        f"Incident: {incident_text}\n"
        f"Severity: {severity.upper()}\n"
        f"Runbook:\n{runbook}"
    )
