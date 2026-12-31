import numpy as np
from rag.models import Embedder


def test_batching_changes_neither_the_order_nor_the_vectors(embedder: Embedder):
    texts = [f"Sentence number {n} " + "and more words " * (n % 7) for n in range(70)]
    together = embedder.passages(texts, texts)
    alone = np.array([embedder.passages([text], [text])[0] for text in texts[::10]])
    assert np.allclose(together[::10], alone, atol=1e-4)


def test_control_tokens_typed_by_a_user_are_plain_text(embedder: Embedder):
    ids = embedder._tokenizer.encode("a [SEP] b [CLS]", encode_special_tokens=True).ids
    assert ids.count(102) == 1, "only the final separator"
    assert ids.count(101) == 1, "only the first token"


def test_very_long_questions_are_cut_and_not_refused(embedder: Embedder):
    assert embedder.question("word " * 20_000).shape == (384,)
