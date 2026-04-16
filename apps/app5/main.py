import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.sdk.platform_sdk import AgentApp

app = AgentApp()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")


@app.tool("summarize_text")
def summarize_text_tool(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return "No input provided."

    words = clean.split()
    sentence_count = clean.count(".") + clean.count("!") + clean.count("?")
    preview = " ".join(words[:18])

    return (
        f"Summary: {preview}" + ("..." if len(words) > 18 else "") + "\n"
        f"Words: {len(words)}\n"
        f"Estimated sentences: {max(1, sentence_count)}"
    )


@app.tool("classify_priority")
def classify_priority_tool(text: str) -> str:
    content = (text or "").lower()
    high_markers = ["outage", "urgent", "sev1", "critical", "down", "blocked"]
    medium_markers = ["slow", "retry", "degraded", "warning", "follow-up"]

    if any(token in content for token in high_markers):
        return "HIGH"
    if any(token in content for token in medium_markers):
        return "MEDIUM"
    return "LOW"


@app.agent("sample_ops_agent")
class SampleOpsAgent:
    def run(self, input_data: str) -> str:
        summary = app.get_tool("summarize_text")(input_data)
        priority = app.get_tool("classify_priority")(input_data)

        return (
            "=== Application: Sample Ops Assistant (app4) ===\n"
            f"Model: {MODEL_NAME}\n"
            f"Priority: {priority}\n\n"
            f"{summary}\n\n"
            "Suggested next step: "
            + (
                "Trigger incident workflow and notify on-call."
                if priority == "HIGH"
                else "Log task and continue normal handling."
            )
        )


@app.agent("planner")
class PlannerAlias:
    def run(self, input_data: str) -> str:
        return app.get_agent("sample_ops_agent").run(input_data)


if __name__ == "__main__":
    app.run_cli()
