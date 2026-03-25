from .base_tool import BaseTool


class DatabaseTool(BaseTool):
    name = "database_tool"

    def __init__(self):
        self.store = {
            "runbook.high": "Bridge, stabilize, update every 15 min",
            "runbook.medium": "Assign owner, validate impact, update hourly",
            "runbook.low": "Collect logs, queue fix, notify reporter",
        }

    def run(self, key: str):
        return self.store.get(key, "Not found")
