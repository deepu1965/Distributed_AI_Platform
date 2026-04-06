class Orchestrator:
    def __init__(self, router, workflow_manager, state_manager):
        self.router = router
        self.workflow_manager = workflow_manager
        self.state_manager = state_manager

    def run(self, input_data: str, kafka_runtime=None):
        if kafka_runtime is None:
            route = self.router.route(input_data)
        else:
            route = kafka_runtime.orchestration_call_agent("task_router_agent", input_data)

        self.state_manager.set("route", route)

        workflow = self.workflow_manager.run(input_data, kafka_runtime=kafka_runtime)
        self.state_manager.set("workflow", workflow)
        return {
            "route": route,
            "workflow": workflow,
            "state": self.state_manager.snapshot(),
        }
