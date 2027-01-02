"""A small open model that runs locally and turns text into vectors."""

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Padding, Tokenizer, Truncation

EMBEDDING_MODEL = "bge-small-en-v1.5@5c38ec7c"
# More at once needs several hundred MB for long texts.
_BATCH = 8
_MAX_TOKENS = 512


class Embedder:
    """BAAI/bge-small-en-v1.5, 384 dimensions."""

    def __init__(self, folder: Path, threads: int = 2):
        tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        tokenizer.truncation = Truncation(max_length=_MAX_TOKENS)
        tokenizer.padding = Padding()
        self._tokenizer = tokenizer.compile()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self._session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )

    def _embed(self, texts: Sequence[str]) -> np.ndarray:
        # Padding wastes work, so each batch holds texts of similar length.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        vectors = np.empty((len(texts), 384), dtype=np.float32)
        for start in range(0, len(order), _BATCH):
            batch = order[start : start + _BATCH]
            # A user who types "[SEP]" gets those letters, not the control token.
            encoded = self._tokenizer.encode_batch([texts[i] for i in batch], encode_special_tokens=True)
            feed = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
            }
            # The model puts the meaning of the whole text into its first token.
            vectors[batch] = self._session.run(None, feed)[0][:, 0]
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def passages(self, titles: Sequence[str], contents: Sequence[str]) -> np.ndarray:
        """Averages a vector of the title and one of title and text. ADR 0006 has the measurements."""
        whole = [f"{title}\n{content}" for title, content in zip(titles, contents, strict=True)]
        return (self._embed(titles) + self._embed(whole)) / 2

    def question(self, text: str) -> np.ndarray:
        # The model was trained with this instruction in front of questions, but not of passages.
        return self._embed([f"Represent this sentence for searching relevant passages: {text}"])[0]


def as_vector(values: np.ndarray) -> str:
    """The text form that pgvector reads."""
    return "[" + ",".join(f"{value:.7g}" for value in values) + "]"
