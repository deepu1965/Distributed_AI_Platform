from .base_agent import BaseAgent


class ExecutionAgent(BaseAgent):
    name = "execution_agent"

    def __init__(self, llm, api_tool):
        self.llm = llm
        self.api_tool = api_tool

    def run(self, input_data: str, reasoning_output: str):
        payload = {
            "request": input_data,
            "summary": reasoning_output[:300],
        }
        mock_result = self.api_tool.run("/v1/notify", payload)
        prompt = (
            "Create final response with sections: Plan, Key Evidence, Recommended Actions.\n\n"
            f"Request: {input_data}\n"
            f"Reasoning: {reasoning_output}\n"
            f"Execution metadata: {mock_result}"
        )
        return self.llm.generate(prompt)
