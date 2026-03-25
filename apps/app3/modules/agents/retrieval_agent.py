from .base_agent import BaseAgent


class RetrievalAgent(BaseAgent):
    name = "retrieval_agent"

    def __init__(self, search_tool, reranker):
        self.search_tool = search_tool
        self.reranker = reranker

    def run(self, input_data: str):
        docs = self.search_tool.run(input_data)
        return self.reranker.rerank(input_data, docs)
