class TaskRouter:
    def route(self, input_data: str):
        text = (input_data or "").lower()
        if any(token in text for token in ["incident", "outage", "sev", "failure"]):
            return "incident"
        if any(token in text for token in ["plan", "strategy", "brief"]):
            return "planning"
        return "general"
