class BaseAgent:
    name = "base_agent"

    def run(self, input_data: str):
        raise NotImplementedError("Agent must implement run()")
