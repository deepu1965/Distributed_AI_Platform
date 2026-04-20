class WorkflowManager:
    def __init__(self, planner_agent, retrieval_agent, reasoning_agent, execution_agent):
        self.planner_agent = planner_agent
        self.retrieval_agent = retrieval_agent
        self.reasoning_agent = reasoning_agent
        self.execution_agent = execution_agent

    def run(self, input_data: str, kafka_runtime=None):
        if kafka_runtime is None:
            plan = self.planner_agent.run(input_data)
            evidence = self.retrieval_agent.run(input_data)
            reasoning = self.reasoning_agent.run(input_data, evidence)
            final_output = self.execution_agent.run(input_data, reasoning)
        else:
            plan = kafka_runtime.orchestration_call_agent("planner_agent", input_data)
            evidence = kafka_runtime.orchestration_call_agent("retrieval_agent", input_data)
            reasoning = kafka_runtime.orchestration_call_agent(
                "reasoning_agent",
                {"input": input_data, "evidence": evidence},
            )
            final_output = kafka_runtime.orchestration_call_agent(
                "execution_agent",
                {"input": input_data, "reasoning": reasoning},
            )

        return {
            "plan": plan,
            "evidence": evidence,
            "reasoning": reasoning,
            "final_output": final_output,
        }
