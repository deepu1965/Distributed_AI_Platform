from .models import AIModelClient
from .orchestration import run_incident_workflow
from .tools import build_response_prompt, get_runbook_for_severity, normalize_severity


def register_app2(app, model_name: str):
    model_client = AIModelClient(model_name)

    @app.tool("classify_incident")
    def classify_incident_tool(incident_text: str) -> str:
        return normalize_severity(model_client.classify_severity(incident_text))

    @app.tool("get_runbook")
    def get_runbook_tool(severity: str) -> str:
        return get_runbook_for_severity(severity)

    @app.tool("draft_incident_response")
    def draft_incident_response_tool(payload: str) -> str:
        prompt = (
            "You are an incident response coordinator node. "
            "Using the content below, produce: "
            "(1) internal action checklist and (2) customer-facing update.\n\n"
            f"{payload}"
        )
        return model_client.generate(prompt)

    @app.tool("compose_incident_prompt")
    def compose_incident_prompt_tool(payload: str) -> str:
        severity = normalize_severity(classify_incident_tool(payload))
        runbook = get_runbook_tool(severity)
        return build_response_prompt(payload, severity, runbook)

    @app.agent("incident_triage_app")
    class IncidentTriageApp:
        def run(self, input_data: str) -> str:
            workflow = run_incident_workflow(model_client, input_data)
            severity = workflow["severity"]
            runbook = workflow["runbook"]
            draft = workflow["draft"]
            return (
                "=== Application: Incident Triage App ===\n"
                f"Model: {model_name}\n"
                f"Severity: {severity.upper()}\n\n"
                f"[Runbook]\n{runbook}\n\n"
                f"[Output]\n{draft}"
            )

    @app.agent("responder")
    class ResponderAlias:
        def run(self, input_data: str) -> str:
            return app.get_agent("incident_triage_app").run(input_data)
