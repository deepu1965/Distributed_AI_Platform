import os
import sys
from typing import List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.sdk.platform_sdk import AgentApp

try:
    from google import genai
except Exception:   
    genai = None

app = AgentApp()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")


def _format_model_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate" in msg:
        return "[Gemini error fallback] quota_or_rate_limit_reached"
    return "[Gemini error fallback] upstream_model_unavailable"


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
        return _format_model_error(exc)


def _local_knowledge_search(query: str) -> List[str]:
    corpus = {
        "kafka": [
            "Kafka consumer groups spread load across worker instances.",
            "Idempotent consumers help with at-least-once delivery semantics.",
            "Lag and partition health are key reliability indicators.",
        ],
        "healthcare": [
            "Healthcare AI systems require traceability and human review paths.",
            "Compliance-driven workflows need strong audit and approval trails.",
            "Safety communication should include uncertainty and escalation cues.",
        ],
    }

    query_l = query.lower()
    matches: List[str] = []
    for key, snippets in corpus.items():
        if key in query_l:
            matches.extend(snippets)

    if not matches:
        matches = [
            "No exact domain match found in local corpus.",
            "Use this result as seed context and connect enterprise search next.",
        ]
    return matches


@app.tool("decompose_question")
def decompose_question_tool(user_goal: str) -> str:
    prompt = (
        "You are a planning node in an agentic system. "
        "Break the user goal into 4 concise investigation steps. "
        "Return numbered lines only.\n\n"
        f"User goal: {user_goal}"
    )
    return _gemini_generate(prompt)


@app.tool("collect_evidence")
def collect_evidence_tool(query: str) -> str:
    evidence = _local_knowledge_search(query)
    joined = "\n".join(f"- {line}" for line in evidence)
    return f"Evidence for '{query}':\n{joined}"


@app.tool("critic_pass")
def critic_pass_tool(material: str) -> str:
    prompt = (
        "You are a critic node in a multi-agent workflow. "
        "Identify gaps and risks in the material below in 5 bullets max.\n\n"
        f"Material:\n{material}"
    )
    return _gemini_generate(prompt)


@app.tool("draft_response")
def draft_response_tool(instructions: str) -> str:
    return _gemini_generate(instructions)


@app.agent("research_brief_app")
class ResearchBriefApp:
    def run(self, input_data: str) -> str:
        plan = app.get_tool("decompose_question")(input_data)
        evidence = app.get_tool("collect_evidence")(input_data)
        critique = app.get_tool("critic_pass")(f"PLAN:\n{plan}\n\nEVIDENCE:\n{evidence}")

        final_prompt = (
            "Write a concise research brief with sections: Overview, Key Findings, "
            "Risks, Recommended Next Actions.\n\n"
            f"User request: {input_data}\n\n"
            f"Plan:\n{plan}\n\n"
            f"Evidence:\n{evidence}\n\n"
            f"Critique:\n{critique}"
        )
        final_brief = app.get_tool("draft_response")(final_prompt)

        return (
            "=== Application: Research Brief App ===\n"
            f"Model: {MODEL_NAME}\n\n"
            f"[Plan]\n{plan}\n\n"
            f"[Evidence]\n{evidence}\n\n"
            f"[Critique]\n{critique}\n\n"
            f"[Final Brief]\n{final_brief}"
        )


@app.agent("planner")
class PlannerAlias:
    def run(self, input_data: str) -> str:
        return app.get_agent("research_brief_app").run(input_data)

if __name__ == "__main__":
    app.run_cli()
