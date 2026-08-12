"""BGE-M3 Embedding + BGE-Reranker server. Ports 8001 (embeddings), 8002 (rerank)."""
import sys
import json
import argparse
from contextlib import asynccontextmanager

import torch
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import AutoModel, AutoTokenizer
from sentence_transformers import CrossEncoder


class EmbedRequest(BaseModel):
    model: str = ""
    input: list[str]


class RerankRequest(BaseModel):
    model: str = ""
    query: str
    documents: list[str]


def load_embedding_model(path: str):
    tokenizer = AutoTokenizer.from_pretrained(path)
    model = AutoModel.from_pretrained(path, trust_remote_code=True)
    model = model.cuda() if torch.cuda.is_available() else model
    model.eval()
    return model, tokenizer


def create_embedding_app(model_path: str):
    model, tokenizer = load_embedding_model(model_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield

    app = FastAPI(title="BGE-M3 Embedding", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"status": "ok", "model": model_path}

    @app.post("/v1/embeddings")
    async def embed(req: EmbedRequest):
        with torch.no_grad():
            inputs = tokenizer(req.input, padding=True, truncation=True, return_tensors="pt")
            if torch.cuda.is_available():
                inputs = {k: v.cuda() for k, v in inputs.items()}
            outputs = model(**inputs)
            # mean pooling
            attention_mask = inputs["attention_mask"]
            hidden = outputs.last_hidden_state
            mask_expanded = attention_mask.unsqueeze(-1).expand(hidden.size()).float()
            pooled = (hidden * mask_expanded).sum(1) / mask_expanded.sum(1)
            embeddings = pooled.cpu().tolist()

        return {"data": [{"embedding": e, "index": i} for i, e in enumerate(embeddings)]}

    return app


def create_reranker_app(model_path: str):
    model = CrossEncoder(model_path, device="cuda" if torch.cuda.is_available() else "cpu")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield

    app = FastAPI(title="BGE-Reranker", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"status": "ok", "model": model_path}

    @app.post("/v1/rerank")
    async def rerank(req: RerankRequest):
        pairs = [[req.query, doc] for doc in req.documents]
        scores = model.predict(pairs)
        if hasattr(scores, "tolist"):
            scores = scores.tolist()

        results = [
            {"index": i, "score": float(s)}
            for i, s in sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        ]
        return {"results": results}

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode")
    emb = sub.add_parser("embedding")
    emb.add_argument("--model", default="/root/autodl-tmp/models/bge-m3")
    emb.add_argument("--port", type=int, default=8001)
    rer = sub.add_parser("reranker")
    rer.add_argument("--model", default="/root/autodl-tmp/models/bge")
    rer.add_argument("--port", type=int, default=8002)
    both = sub.add_parser("both")
    both.add_argument("--embedding-model", default="/root/autodl-tmp/models/bge-m3")
    both.add_argument("--reranker-model", default="/root/autodl-tmp/models/bge")
    both.add_argument("--embedding-port", type=int, default=8001)
    both.add_argument("--reranker-port", type=int, default=8002)
    args = parser.parse_args()

    if args.mode == "embedding":
        uvicorn.run(create_embedding_app(args.model), host="0.0.0.0", port=args.port)
    elif args.mode == "reranker":
        uvicorn.run(create_reranker_app(args.model), host="0.0.0.0", port=args.port)
    else:
        import multiprocessing
        print("Starting both servers...")
        p1 = multiprocessing.Process(
            target=lambda: uvicorn.run(create_embedding_app(args.embedding_model), host="0.0.0.0", port=args.embedding_port)
        )
        p2 = multiprocessing.Process(
            target=lambda: uvicorn.run(create_reranker_app(args.reranker_model), host="0.0.0.0", port=args.reranker_port)
        )
        p1.start()
        p2.start()
        p1.join()
        p2.join()
