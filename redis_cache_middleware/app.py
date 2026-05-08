"""
Redis Semantic Cache Middleware for Relai n8n Chatbot
=====================================================
FastAPI service that wraps Redis Stack vector operations.
n8n HTTP Request nodes call this API for cache search & store.

Endpoints:
  POST /api/cache/search  - KNN vector similarity search
  POST /api/cache/store   - Store query + embedding + response
  GET  /api/cache/stats   - Cache statistics
  DELETE /api/cache/flush - Flush all cache entries
"""

import os
import json
import time
import uuid
import numpy as np
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from redis import Redis
from redis.commands.search.field import VectorField, TextField, TagField, NumericField
from redis.commands.search.indexDefinition import IndexDefinition, IndexType
from redis.commands.search.query import Query


# ─── Configuration ─────────────────────────────────────────────
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")
REDIS_INDEX_NAME = "idx:property_cache"
REDIS_PREFIX = "cache:semantic:"
VECTOR_DIM = 768  # Google Gemini text-embedding-004 dimension
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.90"))
DEFAULT_TTL = int(os.getenv("CACHE_TTL", "86400"))  # 24 hours

# ─── FastAPI App ────────────────────────────────────────────────
app = FastAPI(
    title="Relai Semantic Cache API",
    description="Redis vector cache middleware for n8n real estate chatbot",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Redis Connection ──────────────────────────────────────────
redis_client = Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD or None,
    decode_responses=False,  # We need bytes for vectors
)


# ─── Pydantic Models ───────────────────────────────────────────
class SearchRequest(BaseModel):
    embedding: list[float]
    top_k: int = 1
    threshold: float = SIMILARITY_THRESHOLD


class StoreRequest(BaseModel):
    query: str
    embedding: list[float]
    response: str
    intent: str = "property_search"
    filters: dict = {}
    created_at: Optional[str] = None
    ttl: int = DEFAULT_TTL


class SearchResponse(BaseModel):
    hit: bool
    similarity_score: float
    cached_response: str
    cached_query: str
    cache_lookup_ms: float
    intent: str
    filters: dict


class StoreResponse(BaseModel):
    success: bool
    key: str
    message: str


# ─── Index Management ──────────────────────────────────────────
def ensure_index():
    """Create the RediSearch vector index if it doesn't exist."""
    try:
        redis_client.ft(REDIS_INDEX_NAME).info()
        print(f"[OK] Index '{REDIS_INDEX_NAME}' already exists.")
    except Exception:
        print(f"[INIT] Creating index '{REDIS_INDEX_NAME}'...")
        schema = (
            TextField("$.query", as_name="query"),
            TextField("$.response", as_name="response"),
            TagField("$.intent", as_name="intent"),
            NumericField("$.created_ts", as_name="created_ts"),
            VectorField(
                "$.embedding",
                "FLAT",
                {
                    "TYPE": "FLOAT32",
                    "DIM": VECTOR_DIM,
                    "DISTANCE_METRIC": "COSINE",
                },
                as_name="embedding",
            ),
        )
        definition = IndexDefinition(
            prefix=[REDIS_PREFIX],
            index_type=IndexType.JSON,
        )
        redis_client.ft(REDIS_INDEX_NAME).create_index(
            fields=schema,
            definition=definition,
        )
        print(f"[OK] Index '{REDIS_INDEX_NAME}' created successfully.")


@app.on_event("startup")
async def startup():
    ensure_index()
    print(f"[READY] Redis Semantic Cache API running.")
    print(f"  Redis: {REDIS_HOST}:{REDIS_PORT}")
    print(f"  Vector Dim: {VECTOR_DIM}")
    print(f"  Threshold: {SIMILARITY_THRESHOLD}")
    print(f"  TTL: {DEFAULT_TTL}s")


# ─── Endpoints ──────────────────────────────────────────────────
@app.post("/api/cache/search", response_model=SearchResponse)
async def search_cache(req: SearchRequest):
    """
    Perform KNN vector similarity search against cached queries.
    Returns the best match if similarity > threshold.
    """
    start_ms = time.time() * 1000

    try:
        # Convert embedding to bytes for Redis query
        query_vector = np.array(req.embedding, dtype=np.float32).tobytes()

        # Build KNN query
        q = (
            Query(f"*=>[KNN {req.top_k} @embedding $query_vector AS score]")
            .sort_by("score")
            .return_fields("query", "response", "intent", "score")
            .dialect(2)
        )

        results = redis_client.ft(REDIS_INDEX_NAME).search(
            q, query_params={"query_vector": query_vector}
        )

        lookup_ms = (time.time() * 1000) - start_ms

        if results.total == 0:
            return SearchResponse(
                hit=False,
                similarity_score=0.0,
                cached_response="",
                cached_query="",
                cache_lookup_ms=round(lookup_ms, 2),
                intent="",
                filters={},
            )

        # Redis COSINE distance: 0 = identical, 2 = opposite
        # Similarity = 1 - distance
        best = results.docs[0]
        distance = float(best.score)
        similarity = 1.0 - distance

        if similarity >= req.threshold:
            return SearchResponse(
                hit=True,
                similarity_score=round(similarity, 4),
                cached_response=best.response if isinstance(best.response, str) else best.response.decode(),
                cached_query=best.query if isinstance(best.query, str) else best.query.decode(),
                cache_lookup_ms=round(lookup_ms, 2),
                intent=best.intent if isinstance(best.intent, str) else best.intent.decode(),
                filters={},
            )
        else:
            return SearchResponse(
                hit=False,
                similarity_score=round(similarity, 4),
                cached_response="",
                cached_query=best.query if isinstance(best.query, str) else best.query.decode(),
                cache_lookup_ms=round(lookup_ms, 2),
                intent="",
                filters={},
            )

    except Exception as e:
        lookup_ms = (time.time() * 1000) - start_ms
        print(f"[ERROR] Cache search failed: {e}")
        # On error, return miss so workflow continues normally
        return SearchResponse(
            hit=False,
            similarity_score=0.0,
            cached_response="",
            cached_query="",
            cache_lookup_ms=round(lookup_ms, 2),
            intent="",
            filters={},
        )


@app.post("/api/cache/store", response_model=StoreResponse)
async def store_cache(req: StoreRequest):
    """
    Store a new query + embedding + response in the Redis semantic cache.
    """
    try:
        cache_key = f"{REDIS_PREFIX}{uuid.uuid4().hex[:12]}"
        created_at = req.created_at or datetime.utcnow().isoformat()

        doc = {
            "query": req.query,
            "embedding": req.embedding,
            "response": req.response,
            "intent": req.intent,
            "filters": req.filters,
            "created_at": created_at,
            "created_ts": int(datetime.fromisoformat(created_at.replace("Z", "+00:00")).timestamp()),
        }

        redis_client.json().set(cache_key, "$", doc)

        # Set TTL for automatic expiration
        if req.ttl > 0:
            redis_client.expire(cache_key, req.ttl)

        return StoreResponse(
            success=True,
            key=cache_key,
            message=f"Cached successfully with TTL={req.ttl}s",
        )

    except Exception as e:
        print(f"[ERROR] Cache store failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/cache/stats")
async def cache_stats():
    """Return cache statistics."""
    try:
        info = redis_client.ft(REDIS_INDEX_NAME).info()
        num_docs = int(info.get("num_docs", info.get(b"num_docs", 0)))
        return {
            "total_cached_entries": num_docs,
            "index_name": REDIS_INDEX_NAME,
            "vector_dim": VECTOR_DIM,
            "threshold": SIMILARITY_THRESHOLD,
            "ttl_seconds": DEFAULT_TTL,
        }
    except Exception as e:
        return {"error": str(e)}


@app.delete("/api/cache/flush")
async def flush_cache():
    """Delete all cached entries (manual invalidation)."""
    try:
        # Get all keys with our prefix
        keys = redis_client.keys(f"{REDIS_PREFIX}*")
        if keys:
            redis_client.delete(*keys)
        return {
            "success": True,
            "deleted": len(keys),
            "message": "Cache flushed successfully",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/health")
async def health():
    """Health check."""
    try:
        redis_client.ping()
        return {"status": "healthy", "redis": "connected"}
    except Exception:
        return {"status": "unhealthy", "redis": "disconnected"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8100)
