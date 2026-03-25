class Orchestrator:
    def __init__(self, router, workflow_manager, state_manager):
        self.router = router
        self.workflow_manager = workflow_manager
        self.state_manager = state_manager

    def run(self, input_data: str):
        route = self.router.route(input_data)
        self.state_manager.set("route", route)

        workflow = self.workflow_manager.run(input_data)
        self.state_manager.set("workflow", workflow)
        return {
            "route": route,
            "workflow": workflow,
            "state": self.state_manager.snapshot(),
        }
