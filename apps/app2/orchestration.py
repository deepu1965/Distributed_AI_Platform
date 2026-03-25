from .models import AIModelClient
from .tools import build_response_prompt, get_runbook_for_severity, normalize_severity


def run_incident_workflow(model_client: AIModelClient, incident_text: str):
    severity = normalize_severity(model_client.classify_severity(incident_text))
    runbook = get_runbook_for_severity(severity)
    response_prompt = build_response_prompt(incident_text, severity, runbook)
    draft = model_client.generate(response_prompt)
    return {
        "severity": severity,
        "runbook": runbook,
        "draft": draft,
    }
