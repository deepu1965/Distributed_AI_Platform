import os
import sys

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
    return api_tool.run("/v1/mock", {"payload": payload})


@app.agent("modular_app3")
class ModularApp3Agent:
    def run(self, input_data: str) -> str:
        result = orchestrator.run(input_data)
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
