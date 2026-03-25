class WorkflowManager:
    def __init__(self, planner_agent, retrieval_agent, reasoning_agent, execution_agent):
        self.planner_agent = planner_agent
        self.retrieval_agent = retrieval_agent
        self.reasoning_agent = reasoning_agent
        self.execution_agent = execution_agent

    def run(self, input_data: str):
        plan = self.planner_agent.run(input_data)
        evidence = self.retrieval_agent.run(input_data)
        reasoning = self.reasoning_agent.run(input_data, evidence)
        final_output = self.execution_agent.run(input_data, reasoning)
        return {
            "plan": plan,
            "evidence": evidence,
            "reasoning": reasoning,
            "final_output": final_output,
        }
