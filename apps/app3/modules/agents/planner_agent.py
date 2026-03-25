from .base_agent import BaseAgent


class PlannerAgent(BaseAgent):
    name = "planner_agent"

    def run(self, input_data: str):
        return [
            f"Understand request: {input_data}",
            "Retrieve supporting evidence",
            "Reason over evidence",
            "Execute response generation",
        ]
