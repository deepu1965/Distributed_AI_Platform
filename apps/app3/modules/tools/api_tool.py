from .base_tool import BaseTool


class APITool(BaseTool):
    name = "api_tool"

    def run(self, endpoint: str, payload=None):
        return {
            "endpoint": endpoint,
            "status": "mock_ok",
            "payload": payload or {},
        }
