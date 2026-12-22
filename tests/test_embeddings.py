from types import SimpleNamespace

import pytest

from core.llm import AraniLLM
import models.embeddings as embeddings


class FakeOpenAI:
    response_data = []
    request_error = None

    def __init__(self, *, base_url, api_key, timeout):
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.embeddings = self

    def create(self, **kwargs):
        if self.request_error:
            raise self.request_error
        assert kwargs["model"] == "local-embedding"
        assert kwargs["encoding_format"] == "float"
        return SimpleNamespace(data=self.response_data)


def test_local_embedding_client_validates_loopback_and_sorts_vectors(monkeypatch):
    monkeypatch.setattr(embeddings, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        AraniLLM,
        "_discover_foundry_endpoint",
        lambda url: AraniLLM._validate_local_endpoint(url),
    )
    FakeOpenAI.response_data = [
        SimpleNamespace(index=1, embedding=[0.0, 1.0]),
        SimpleNamespace(index=0, embedding=[1.0, 0.0]),
    ]

    client = embeddings.LocalEmbeddingClient(
        "local-embedding",
        "http://127.0.0.1:64733/v1",
    )

    assert client.base_url == "http://127.0.0.1:64733/v1"
    assert client.embed(["first", "second"]) == [[1.0, 0.0], [0.0, 1.0]]
    with pytest.raises(ValueError, match="Remote model endpoints"):
        embeddings.LocalEmbeddingClient(
            "local-embedding",
            "http://example.com/v1",
        )


def test_local_embedding_client_rejects_invalid_batches_and_vectors(monkeypatch):
    monkeypatch.setattr(embeddings, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        AraniLLM,
        "_discover_foundry_endpoint",
        lambda url: AraniLLM._validate_local_endpoint(url),
    )
    client = embeddings.LocalEmbeddingClient(
        "local-embedding",
        "http://127.0.0.1:64733/v1",
    )

    with pytest.raises(ValueError, match="input batch"):
        client.embed([""])

    FakeOpenAI.response_data = [
        SimpleNamespace(index=0, embedding=[float("nan")]),
    ]
    with pytest.raises(embeddings.LocalEmbeddingError, match="invalid vector"):
        client.embed(["document"])
    FakeOpenAI.response_data = [
        SimpleNamespace(index=0, embedding=[1.0]),
        SimpleNamespace(index=0, embedding=[0.0]),
    ]
    with pytest.raises(embeddings.LocalEmbeddingError, match="incomplete batch"):
        client.embed(["first", "second"])


def test_local_embedding_client_surfaces_local_service_failures(monkeypatch):
    monkeypatch.setattr(embeddings, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(
        AraniLLM,
        "_discover_foundry_endpoint",
        lambda url: AraniLLM._validate_local_endpoint(url),
    )
    FakeOpenAI.request_error = ConnectionError("service unavailable")
    client = embeddings.LocalEmbeddingClient(
        "local-embedding",
        "http://127.0.0.1:64733/v1",
    )

    with pytest.raises(embeddings.LocalEmbeddingError, match="could not process"):
        client.embed(["document"])
    FakeOpenAI.request_error = None
