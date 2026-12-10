from abc import ABC, abstractmethod
from math import isfinite

from google import genai
from google.genai import types

from backend.app.core.config import get_settings


class EmbeddingService(ABC):
    @property
    def cache_namespace(self) -> str:
        return type(self).__qualname__

    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        """Generate a 768-dimensional embedding vector for the given text."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_text(text) for text in texts]


class GeminiEmbeddingService(EmbeddingService):
    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        settings = get_settings()
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_EMBEDDING_MODEL
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not configured.")
        self.client = genai.Client(api_key=self.api_key, http_options=types.HttpOptions(timeout=12000))

    @property
    def cache_namespace(self) -> str:
        return self.model

    def embed_text(self, text: str) -> list[float]:
        cleaned = text.strip()
        if not cleaned:
            return [0.0] * 768
        return self.embed_texts([cleaned])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.model.removeprefix("models/") != "gemini-embedding-001":
            return [self._request(text)[0] for text in texts]
        return self._request(texts)

    def _request(self, contents: str | list[str]) -> list[list[float]]:
        response = self.client.models.embed_content(
            model=self.model,
            contents=contents,
            config=types.EmbedContentConfig(output_dimensionality=768),
        )
        vectors = [list(embedding.values or []) for embedding in response.embeddings or []]
        expected = len(contents) if isinstance(contents, list) else 1
        if len(vectors) != expected or any(
            len(vector) != 768 or any(not isfinite(value) for value in vector) for vector in vectors
        ):
            raise ValueError("Gemini returned an invalid embedding.")
        return vectors
