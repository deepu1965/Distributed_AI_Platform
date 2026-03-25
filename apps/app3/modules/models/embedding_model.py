class EmbeddingModel:
    def embed(self, text: str):
        base = sum(ord(ch) for ch in (text or ""))
        return [((base + i * 17) % 1000) / 1000 for i in range(8)]
