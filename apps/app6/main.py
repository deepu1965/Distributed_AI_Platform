import os
import sys
import json

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO_ROOT)

from system.sdk.platform_sdk import AgentApp

from apps.app3.modules.agents.execution_agent import ExecutionAgent
from apps.app3.modules.agents.planner_agent import PlannerAgent
from apps.app3.modules.agents.reasoning_agent import ReasoningAgent
from apps.app3.modules.agents.retrieval_agent import RetrievalAgent
from apps.app3.modules.models.model_registry import ModelRegistry
from apps.app3.modules.orchestration.orchestrator import Orchestrator
from apps.app3.modules.orchestration.state_manager import StateManager
from apps.app3.modules.orchestration.task_router import TaskRouter
from apps.app3.modules.orchestration.workflow_manager import WorkflowManager
from apps.app3.modules.tools.api_tool import APITool
from apps.app3.modules.tools.calculator_tool import CalculatorTool
from apps.app3.modules.tools.database_tool import DatabaseTool
from apps.app3.modules.tools.search_tool import SearchTool

app = AgentApp()
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
kafka_runtime = app.create_kafka_runtime("app3")

model_registry = ModelRegistry(MODEL_NAME)
search_tool = SearchTool()
calculator_tool = CalculatorTool()
database_tool = DatabaseTool()
api_tool = APITool()

planner_agent = PlannerAgent()
retrieval_agent = RetrievalAgent(search_tool=search_tool, reranker=model_registry.reranker)
reasoning_agent = ReasoningAgent(llm=model_registry.llm)
execution_agent = ExecutionAgent(llm=model_registry.llm, api_tool=api_tool)

workflow_manager = WorkflowManager(
    planner_agent=planner_agent,
    retrieval_agent=retrieval_agent,
    reasoning_agent=reasoning_agent,
    execution_agent=execution_agent,
)
orchestrator = Orchestrator(
    router=TaskRouter(),
    workflow_manager=workflow_manager,
    state_manager=StateManager(),
)


def _task_router_agent(payload: str):
    return orchestrator.router.route(payload)


def _planner_agent(payload: str):
    return planner_agent.run(payload)


def _retrieval_agent(payload: str):
    # Avoid nested runtime request/reply deadlock by calling the tool locally.
    docs = search_tool.run(payload)
    return model_registry.reranker.rerank(payload, docs)


def _reasoning_agent(payload):
    input_data = payload.get("input", "")
    evidence = payload.get("evidence", [])
    return reasoning_agent.run(input_data, evidence)


def _execution_agent(payload):
    input_data = payload.get("input", "")
    reasoning_output = payload.get("reasoning", "")
    # Avoid nested runtime request/reply deadlock by calling the tool locally.
    api_result = api_tool.run(
        "/v1/notify",
        {
            "request": input_data,
            "summary": reasoning_output[:300],
        },
    )
    prompt = (
        "Create final response with sections: Plan, Key Evidence, Recommended Actions.\n\n"
        f"Request: {input_data}\n"
        f"Reasoning: {reasoning_output}\n"
        f"Execution metadata: {api_result}"
    )
    return model_registry.llm.generate(prompt)


kafka_runtime.register_agent_handler("task_router_agent", _task_router_agent)
kafka_runtime.register_agent_handler("planner_agent", _planner_agent)
kafka_runtime.register_agent_handler("retrieval_agent", _retrieval_agent)
kafka_runtime.register_agent_handler("reasoning_agent", _reasoning_agent)
kafka_runtime.register_agent_handler("execution_agent", _execution_agent)


def _search_tool_handler(payload):
    return search_tool.run(payload)


def _calculator_tool_handler(payload):
    return calculator_tool.run(payload)


def _database_tool_handler(payload):
    return database_tool.run(payload)


def _api_tool_handler(payload):
    if isinstance(payload, dict):
        endpoint = payload.get("endpoint", "/v1/mock")
        body = payload.get("payload", {})
        return api_tool.run(endpoint, body)
    return api_tool.run("/v1/mock", {"payload": payload})


kafka_runtime.register_tool_handler("search_tool", _search_tool_handler)
kafka_runtime.register_tool_handler("calculator_tool", _calculator_tool_handler)
kafka_runtime.register_tool_handler("database_tool", _database_tool_handler)
kafka_runtime.register_tool_handler("api_tool", _api_tool_handler)
kafka_runtime.start()


@app.tool("search_tool")
def search_tool_api(query: str):
    return search_tool.run(query)


@app.tool("calculator_tool")
def calculator_tool_api(expression: str):
    return calculator_tool.run(expression)


@app.tool("database_tool")
def database_tool_api(key: str):
    return database_tool.run(key)


@app.tool("api_tool")
def api_tool_api(payload: str):
    if payload and payload.startswith("{"):
        try:
            parsed = json.loads(payload)
            endpoint = parsed.get("endpoint", "/v1/mock")
            body = parsed.get("payload", {})
            return api_tool.run(endpoint, body)
        except Exception:
            pass
    return api_tool.run("/v1/mock", {"payload": payload})


@app.agent("modular_app3")
class ModularApp3Agent:
    def run(self, input_data: str) -> str:
        result = orchestrator.run(input_data, kafka_runtime=kafka_runtime)
        route = result["route"]
        workflow = result["workflow"]
        plan = "\n".join(f"{idx + 1}. {step}" for idx, step in enumerate(workflow["plan"]))
        evidence = "\n".join(f"- {doc}" for doc in workflow["evidence"][:5])

        return (
            "=== Application: Modular App3 ===\n"
            f"Model: {MODEL_NAME}\n"
            f"Route: {route}\n\n"
            f"[Plan]\n{plan}\n\n"
            f"[Evidence]\n{evidence}\n\n"
            f"[Reasoning]\n{workflow['reasoning']}\n\n"
            f"[Final Output]\n{workflow['final_output']}"
        )


@app.agent("planner")
class PlannerAlias:
    def run(self, input_data: str) -> str:
        return app.get_agent("modular_app3").run(input_data)


if __name__ == "__main__":
    app.run_cli()
