"""Loads the data that ships with the project: `python -m rag.ingest knowledge retail`."""

import argparse
import os
import time
from pathlib import Path

import psycopg

from rag import graph, knowledge, retail
from rag.database import connect
from rag.models import EMBEDDING_MODEL, Embedder, as_vector


def store_bundled(connection: psycopg.Connection, embedder: Embedder, documents: list[knowledge.Document]) -> None:
    """Replaces all bundled documents at once, so a search never sees half of them."""
    chunks = [
        (document.id, position, chunk) for document in documents for position, chunk in enumerate(document.chunks)
    ]
    vectors = embedder.passages([chunk.title for *_, chunk in chunks], [chunk.content for *_, chunk in chunks])
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM kb.documents WHERE origin = 'bundled'")
        cursor.executemany(
            "INSERT INTO kb.documents"
            " (id, title, audience, origin, state, submitted_by, warnings, content_sha256, embedding_model)"
            " VALUES (%s, %s, %s, 'bundled', 'published', 'repository', %s, %s, %s)",
            [(d.id, d.title, d.audience, list(d.warnings), d.sha256, EMBEDDING_MODEL) for d in documents],
        )
        cursor.executemany(
            "INSERT INTO kb.chunks (id, document_id, position, title, content, embedding)"
            " VALUES (%s, %s, %s, %s, %s, %s::vector)",
            [
                (chunk.id, document, position, chunk.title, chunk.content, as_vector(vector))
                for (document, position, chunk), vector in zip(chunks, vectors, strict=True)
            ],
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("steps", nargs="+", choices=["knowledge", "retail", "graph"])
    steps = parser.parse_args().steps
    assets = Path(os.environ.get("ASSETS_DIR", "/assets"))
    with connect() as connection:
        for step in steps:
            started = time.monotonic()
            if step == "knowledge":
                files = sorted((assets / "policies").glob("*.md"))
                documents = [knowledge.parse(file.stem, file.read_bytes()) for file in files]
                store_bundled(connection, Embedder(assets / "models" / "embedder"), documents)
                summary = f"{len(documents)} documents, {sum(len(d.chunks) for d in documents)} chunks"
            elif step == "graph":
                products, found = graph.load(connection, graph.connect())
                summary = f"{products} products, {found} pairs bought by the same customers"
            else:
                shop = retail.build(retail.read(assets / "retail" / "online_retail_ii.zip"))
                retail.store(connection, shop)
                summary = f"{len(shop.customers)} customers, {len(shop.orders)} orders, {len(shop.items)} lines"
            print(f"{step}: {summary} in {time.monotonic() - started:.1f} s", flush=True)


if __name__ == "__main__":
    main()
