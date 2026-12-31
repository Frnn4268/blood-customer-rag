"""Finds the passages that can answer a question."""

from dataclasses import dataclass

import psycopg

from rag.models import EMBEDDING_MODEL, Embedder, as_vector


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    content: str
    # Similarity between -1 and 1.
    score: float


class Search:
    def __init__(self, embedder: Embedder):
        self._embedder = embedder

    def find(self, cursor: psycopg.Cursor, question: str, limit: int = 5) -> list[Passage]:
        """The best passages, best first. PostgreSQL's policies decide which ones exist for the caller."""
        # `<#>` is the negative inner product.
        cursor.execute(
            "SELECT c.id, c.title, c.content, -(c.embedding <#> %(vector)s::vector) AS score"
            " FROM kb.chunks AS c JOIN kb.documents AS d ON d.id = c.document_id"
            " WHERE d.embedding_model = %(model)s ORDER BY c.embedding <#> %(vector)s::vector, c.id LIMIT %(limit)s",
            {"vector": as_vector(self._embedder.question(question)), "model": EMBEDDING_MODEL, "limit": limit},
        )
        return [Passage(*row) for row in cursor.fetchall()]
