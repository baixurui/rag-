from app.retrievers.reranking_retriever import _cosine


def test_cosine_dimension_mismatch_returns_zero():
    assert _cosine([1.0, 2.0, 3.0], [1.0]) == 0.0
