from .base_tool import BaseTool


class SearchTool(BaseTool):
    name = "search_tool"

    def __init__(self):
        self.corpus = {
            "incident": [
                "Incident response requires clear ownership and communication cadence.",
                "Capture impact, timeline, and mitigations before customer communication.",
            ],
            "kafka": [
                "Kafka consumer groups distribute messages across workers.",
                "Monitor lag to detect backpressure and scaling needs.",
            ],
            "agents": [
                "Multi-agent systems often separate planning, retrieval, and execution.",
                "Orchestration improves reliability when each node has a single purpose.",
            ],
        }

    def run(self, query: str):
        query_l = (query or "").lower()
        results = []
        for key, docs in self.corpus.items():
            if key in query_l:
                results.extend(docs)
        if not results:
            results = ["No direct match found in local corpus."]
        return results
