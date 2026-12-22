"""Strictly loopback-only client for OpenAI-compatible local embeddings."""

from __future__ import annotations

import math

from openai import OpenAI

from core.llm import AraniLLM


class LocalEmbeddingError(RuntimeError):
    """Raised when a configured local embedding service cannot satisfy a request."""


class LocalEmbeddingClient:
    MAX_BATCH_ITEMS = 100
    MAX_INPUT_CHARS = 100_000

    def __init__(self, model: str, configured_url: str):
        if not isinstance(model, str) or not model.strip():
            raise ValueError("A local embedding model name is required.")
        self.model = model.strip()
        self.base_url = AraniLLM._discover_foundry_endpoint(configured_url)
        self.client = OpenAI(
            base_url=self.base_url,
            api_key="arani-local",
            timeout=30.0,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        if (
            not isinstance(texts, list)
            or not texts
            or len(texts) > self.MAX_BATCH_ITEMS
            or any(not isinstance(text, str) or not text.strip() for text in texts)
            or sum(len(text) for text in texts) > self.MAX_INPUT_CHARS
        ):
            raise ValueError("Embedding input batch is empty or exceeds local limits.")
        def request():
            return self.client.embeddings.create(
                model=self.model,
                input=texts,
                encoding_format="float",
            )

        try:
            try:
                response = request()
            except Exception as error:
                if (getattr(error, "status_code", None) != 400
                        or "model not loaded" not in str(error).lower()
                        or not AraniLLM._ensure_model_loaded(self.model)):
                    raise
                response = request()
        except Exception as exc:
            raise LocalEmbeddingError(
                "The configured local embedding service could not process the request."
            ) from exc
        items = list(response.data)
        try:
            indices = [item.index for item in items]
        except AttributeError as exc:
            raise LocalEmbeddingError(
                "The local embedding service returned an invalid batch."
            ) from exc
        if (
            len(items) != len(texts)
            or any(type(index) is not int for index in indices)
            or sorted(indices) != list(range(len(texts)))
        ):
            raise LocalEmbeddingError("The local embedding service returned an incomplete batch.")
        items.sort(key=lambda item: item.index)
        vectors = []
        dimension = None
        for item in items:
            try:
                vector = [float(value) for value in item.embedding]
            except (AttributeError, TypeError, ValueError, OverflowError) as exc:
                raise LocalEmbeddingError(
                    "The local embedding service returned an invalid vector."
                ) from exc
            if not vector or not all(math.isfinite(value) for value in vector):
                raise LocalEmbeddingError("The local embedding service returned invalid vector values.")
            if dimension is not None and len(vector) != dimension:
                raise LocalEmbeddingError("The local embedding service returned inconsistent vector sizes.")
            dimension = len(vector)
            vectors.append(vector)
        return vectors
