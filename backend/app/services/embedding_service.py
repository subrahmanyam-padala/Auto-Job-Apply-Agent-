from abc import ABC, abstractmethod
from google import genai

from backend.app.core.config import get_settings


class EmbeddingService(ABC):
    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        """Generate a 768-dimensional embedding vector for the given text."""


class GeminiEmbeddingService(EmbeddingService):
    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        settings = get_settings()
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_EMBEDDING_MODEL
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not configured.")
        self.client = genai.Client(api_key=self.api_key)

    def embed_text(self, text: str) -> list[float]:
        cleaned = text.strip()
        if not cleaned:
            return [0.0] * 768
        response = self.client.models.embed_content(
            model=self.model,
            contents=cleaned,
        )
        return list(response.embeddings[0].values)
