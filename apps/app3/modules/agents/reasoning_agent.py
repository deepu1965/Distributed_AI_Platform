from .base_agent import BaseAgent


class ReasoningAgent(BaseAgent):
    name = "reasoning_agent"

    def __init__(self, llm):
        self.llm = llm

    def run(self, input_data: str, evidence):
        prompt = (
            "You are a reasoning agent. Summarize evidence and derive practical insights.\n\n"
            f"Input: {input_data}\n"
            f"Evidence:\n- " + "\n- ".join(evidence[:5])
        )
        return self.llm.generate(prompt)
