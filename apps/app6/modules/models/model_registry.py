from .embedding_model import EmbeddingModel
from .llm_wrapper import LLMWrapper
from .reranker import Reranker


class ModelRegistry:
    def __init__(self, model_name: str):
        self.llm = LLMWrapper(model_name)
        self.embedding = EmbeddingModel()
        self.reranker = Reranker()
