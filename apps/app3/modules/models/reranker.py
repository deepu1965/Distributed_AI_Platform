class Reranker:
    def rerank(self, query: str, docs):
        query_tokens = set((query or "").lower().split())

        def score(doc):
            doc_tokens = set((doc or "").lower().split())
            return len(query_tokens.intersection(doc_tokens))

        return sorted(docs, key=score, reverse=True)
