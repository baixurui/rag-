from types import SimpleNamespace
import pytest
from app.core.config import Settings
from app.retrievers.hybrid_retriever import HybridRetriever, lexical_terms, reciprocal_rank_fusion
from app.services import rag_components
from app.services.query_rewriter import PROMPT_VERSION, QueryRewriter, RewrittenQuery


def test_lexical_terms_keep_chinese_bigrams_and_exact_identifier():
    terms = lexical_terms("变压器 RXX09FZO22622-SD_13 变压器")
    assert "变压" in terms
    assert "压器" in terms
    assert "rxx09fzo22622-sd_13" in terms
    assert terms.count("变压") == 2


def test_rrf_rewards_agreement_between_semantic_and_keyword_routes():
    fused = reciprocal_rank_fusion(
        {"semantic-only": 1, "both": 2},
        {"both": 1, "keyword-only": 2},
        semantic_weight=1.0,
        keyword_weight=1.0,
        rrf_k=60,
    )
    assert fused["both"] > fused["semantic-only"]
    assert fused["both"] > fused["keyword-only"]


def test_parent_ranks_count_distinct_parents_not_duplicate_children():
    hits = [
        SimpleNamespace(parent_id="p1"),
        SimpleNamespace(parent_id="p1"),
        SimpleNamespace(parent_id="p2"),
    ]
    assert HybridRetriever._parent_ranks(hits) == {"p1": 1, "p2": 2}


@pytest.mark.asyncio
async def test_hybrid_retrieval_runs_semantic_and_keyword_routes(monkeypatch):
    retriever = HybridRetriever(None, None, query_rewriter=object())
    seen = []
    async def semantic(query, kb_ids, owner_id):
        seen.append(("semantic", query, kb_ids, owner_id))
        return [SimpleNamespace(parent_id="p-sem"), SimpleNamespace(parent_id="p-both")], [1.0]
    async def keyword(query, kb_ids, owner_id):
        seen.append(("keyword", query, kb_ids, owner_id))
        return [SimpleNamespace(parent_id="p-both")]
    async def load(parent_ids, kb_ids):
        seen.append(("load", parent_ids, kb_ids))
        return [SimpleNamespace(parent_id="p-both")]
    async def rerank(query, parents, scores):
        seen.append(("rerank", query, list(scores)))
        return ["result"]
    monkeypatch.setattr(retriever, "_semantic_child_hits", semantic)
    monkeypatch.setattr(retriever, "_keyword_child_hits", keyword)
    monkeypatch.setattr(retriever, "_load_parent_chunks", load)
    monkeypatch.setattr(retriever, "_rerank_parents", rerank)
    result = await retriever.retrieve_with_queries("语义", "关键词", "原问题", ["kb-1"], "owner-1")
    assert result == ["result"]
    assert ("semantic", "语义", ["kb-1"], "owner-1") in seen
    assert ("keyword", "关键词", ["kb-1"], "owner-1") in seen
    loaded = next(item for item in seen if item[0] == "load")
    assert loaded[1][0] == "p-both"


@pytest.mark.asyncio
async def test_hybrid_retrieval_passes_history_and_uses_standalone_query(monkeypatch):
    captured = {}

    class Rewriter:
        async def rewrite(self, query, history=None):
            captured["rewrite_query"] = query
            captured["history"] = history
            return RewrittenQuery(
                original=query,
                semantic_query="国电电力2023年营业收入同比增长多少？",
                keywords=["国电电力", "2023年", "同比增长"],
            )

    retriever = HybridRetriever(None, None, query_rewriter=Rewriter())

    async def retrieve_with_queries(
        semantic_query, keyword_query, rerank_query, kb_ids, owner_id
    ):
        captured["routes"] = (
            semantic_query, keyword_query, rerank_query, kb_ids, owner_id
        )
        return ["result"]

    monkeypatch.setattr(retriever, "retrieve_with_queries", retrieve_with_queries)
    history = [{"role": "user", "content": "国电电力2023年的营业收入是多少？"}]

    result = await retriever.retrieve(
        "同比增长多少？",
        ["kb-1"],
        owner_id="owner-1",
        history=history,
    )

    semantic_query, keyword_query, rerank_query, kb_ids, owner_id = captured["routes"]
    assert result == ["result"]
    assert captured["history"] == history
    assert "同比增长多少？" in semantic_query
    assert "国电电力2023年营业收入同比增长多少？" in semantic_query
    assert "国电电力" in keyword_query
    assert rerank_query == "国电电力2023年营业收入同比增长多少？"
    assert kb_ids == ["kb-1"]
    assert owner_id == "owner-1"


class FakeLLM:
    def __init__(self, output):
        self.output = output
        self.calls = 0
        self.messages = []
        self.message_calls = []
    async def stream(self, messages, context):
        self.calls += 1
        self.messages = messages
        self.message_calls.append(messages)
        yield self.output


@pytest.mark.asyncio
async def test_query_rewriter_uses_structured_prompt_preserves_identifiers_and_caches():
    llm = FakeLLM('{"semantic_query":"变压器运输冲击后的检测项目","keywords":["变压器","冲击"]}')
    rewriter = QueryRewriter(llm, timeout_seconds=1, cache_size=2)
    query = "文档标题：变压器-RXX09FZO22622-SD_13\n冲击后要做什么检测？"
    first = await rewriter.rewrite(query)
    second = await rewriter.rewrite(query)
    assert first.version == PROMPT_VERSION
    assert first.used_fallback is False
    assert "RXX09FZO22622-SD_13" in first.keywords
    assert second == first
    assert llm.calls == 1
    prompt = llm.messages[0]["content"]
    for section in ("# Role", "# Task", "# Context", "# Constraints", "# Examples", "# Output Format"):
        assert section in prompt



@pytest.mark.asyncio
async def test_query_rewriter_uses_history_in_prompt_and_cache_key():
    llm = FakeLLM(
        '{"semantic_query":"国电电力2023年营业收入同比增长多少？","keywords":["国电电力","2023年","营业收入","同比增长"]}'
    )
    rewriter = QueryRewriter(llm, timeout_seconds=1, cache_size=4)
    current = "它呢？"
    history_a = [{"role": "user", "content": "介绍一下国电电力"}]
    history_b = [{"role": "user", "content": "介绍一下润本股份"}]

    await rewriter.rewrite(current, history=history_a)
    await rewriter.rewrite(current, history=history_b)
    await rewriter.rewrite(current, history=history_a)

    assert llm.calls == 2
    assert "国电电力" in llm.message_calls[0][1]["content"]
    assert "润本股份" in llm.message_calls[1][1]["content"]
    assert '"current_query":"它呢？"' in llm.message_calls[0][1]["content"]


@pytest.mark.asyncio
async def test_query_rewriter_fails_open_on_invalid_json():
    rewriter = QueryRewriter(FakeLLM("not-json"), timeout_seconds=1, cache_size=0)
    query = "GIS ASK09FZO22302-SD_23_05 冲击检查"
    result = await rewriter.rewrite(query)
    assert result.used_fallback is True
    assert result.semantic_query == query
    assert "ASK09FZO22302-SD_23_05" in result.keywords
    assert "ValueError" in result.error


def test_v4_plus_is_the_only_runtime_retrieval_path(monkeypatch):
    embedding_client = object()
    reranker_client = object()
    vector_store = object()
    llm_client = object()
    rag_components.reset_rag_components()
    monkeypatch.setattr(rag_components, "get_embedding_client", lambda: embedding_client)
    monkeypatch.setattr(rag_components, "get_reranker_client", lambda: reranker_client)
    monkeypatch.setattr(rag_components, "get_vector_store", lambda: vector_store)
    monkeypatch.setattr(rag_components, "get_llm_client", lambda: llm_client)

    retriever = rag_components.get_retriever()

    assert isinstance(retriever, HybridRetriever)
    assert isinstance(retriever.query_rewriter, QueryRewriter)
    assert retriever.query_rewriter.llm_client is llm_client
    assert "retrieval_strategy" not in Settings.model_fields
