"""Text -> vector, with an embedding model that Ollama runs on this computer."""

import httpx
import numpy as np

from ..config import settings

BATCH = 32  # texts sent together: faster than one by one, and gentle on memory


class EmbeddingError(RuntimeError):
    """The embedding model could not reply. The message tells the user what to do."""


def _encode(texts: list[str]) -> np.ndarray:
    """One row per text. Rows get length 1, so a dot product is the cosine similarity."""
    rows = []
    with httpx.Client(base_url=settings.OLLAMA_URL, timeout=120) as client:
        for start in range(0, len(texts), BATCH):
            try:
                reply = client.post("/api/embed", json={"model": settings.EMBED_MODEL,
                                                        "input": texts[start : start + BATCH]})
                reply.raise_for_status()
            except httpx.HTTPStatusError as error:
                raise EmbeddingError("The embedding model reported a problem. Check that you ran: "
                                     f"ollama pull {settings.EMBED_MODEL}") from error
            except httpx.HTTPError as error:
                raise EmbeddingError("Ollama is not running. Open it, then try again.") from error
            rows.extend(reply.json()["embeddings"])
    vectors = np.asarray(rows, dtype="float32")
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


def encode_passages(title: str, texts: list[str]) -> np.ndarray:
    return _encode([settings.PASSAGE_FORMAT.format(title=title or "none", text=t) for t in texts])


def encode_question(text: str) -> np.ndarray:
    return _encode([settings.QUESTION_FORMAT.format(text=text)])[0]
