from .models import AIModelClient
from .tools import normalize_severity


def run_incident_workflow(model_client: AIModelClient, incident_text: str, kafka_runtime):
    severity = normalize_severity(
        kafka_runtime.orchestration_call_agent("severity_classifier_agent", incident_text)
    )

    runbook = kafka_runtime.agent_call_tool(
        "runbook_tool",
        severity,
    )

    response_prompt = kafka_runtime.agent_call_tool(
        "compose_incident_prompt_tool",
        {
            "incident_text": incident_text,
            "severity": severity,
            "runbook": runbook,
        },
    )

    draft = kafka_runtime.orchestration_call_agent("response_drafter_agent", response_prompt)

    return {
        "severity": severity,
        "runbook": runbook,
        "draft": draft,
    }
