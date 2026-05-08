# 🏠 Relai - Real Estate AI Chatbot with Semantic Cache

An intelligent real estate chatbot for Hyderabad properties, built with **n8n**, **Google Gemini**, and **Redis Vector Search** for semantic caching.

![n8n](https://img.shields.io/badge/n8n-Workflow_Automation-FF6D5A?logo=n8n)
![Redis](https://img.shields.io/badge/Redis_Stack-Vector_Search-DC382D?logo=redis)
![FastAPI](https://img.shields.io/badge/FastAPI-Cache_Middleware-009688?logo=fastapi)
![Gemini](https://img.shields.io/badge/Google_Gemini-Embeddings_+_LLM-4285F4?logo=google)

---

## 📋 Architecture

```
Chat Trigger
   ↓
Edit Fields (extract query + start timer)
   ↓
Generate Embedding (Google Gemini embedding-001)
   ↓
Extract Embedding (parse vector)
   ↓
Redis Semantic Cache Search (KNN cosine similarity)
   ↓
┌─── IF similarity ≥ 0.90 ───┐
│                              │
✅ Cache HIT                  ❌ Cache MISS
│                              │
Return cached response         AI Agent (Gemini + PostgreSQL)
(~200ms ⚡)                       ↓
                              Store in Redis Cache
                                  ↓
                              Return response (~3-5s)
```

## 🧩 Components

| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Workflow Engine** | n8n | Orchestrates the entire flow |
| **LLM** | Google Gemini | Chat responses + query understanding |
| **Embeddings** | Google Gemini `gemini-embedding-001` | Vectorize user queries |
| **Vector Cache** | Redis Stack (RediSearch) | KNN cosine similarity search |
| **Cache API** | FastAPI | Middleware wrapping Redis operations |
| **Database** | Supabase PostgreSQL | Property data storage |
| **Memory** | n8n Buffer Window | Last 7 messages conversation context |

## 📁 Project Structure

```
relai-n8n/
├── My workflow 2reali_semantic_cache.json   # n8n workflow (import this)
├── My workflow 2reali.json                  # Original workflow (no cache)
├── docker-compose.yml                       # Redis Stack + Cache Middleware
├── redis_cache_middleware/
│   ├── app.py                               # FastAPI cache middleware
│   ├── requirements.txt                     # Python dependencies
│   └── Dockerfile                           # Container build
└── README.md                                # This file
```

## 🚀 Quick Start

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running
- A [Google AI API Key](https://aistudio.google.com/apikey) (free)
- Supabase account with property data (or any PostgreSQL database)

### Step 1: Clone the repository

```bash
git clone https://github.com/adithyar-git/n8n-.git
cd n8n-
```

### Step 2: Start Redis Stack + Cache Middleware

```bash
docker-compose up -d
```

This starts:
- **Redis Stack** on `localhost:6379` (vector search + JSON)
- **RedisInsight UI** on `http://localhost:8001` (visual cache viewer)
- **Cache Middleware API** on `http://localhost:8100` (FastAPI)

### Step 3: Verify services are running

```bash
# Health check
curl http://localhost:8100/health
# Expected: {"status":"healthy","redis":"connected"}

# Cache stats
curl http://localhost:8100/api/cache/stats
```

### Step 4: Start n8n locally

```bash
docker run -d --name n8n-local \
  -p 5678:5678 \
  -e N8N_RESTRICT_SSRF_IP_ADDRESSES=false \
  --add-host=host.docker.internal:host-gateway \
  -v n8n_data:/home/node/.n8n \
  n8nio/n8n
```

Open **http://localhost:5678** in your browser.

### Step 5: Import the workflow

1. Open n8n at `http://localhost:5678`
2. Create a new workflow
3. Click **⋮ menu** → **Import from File**
4. Select `My workflow 2reali_semantic_cache.json`

### Step 6: Configure credentials

You need to set up **3 credentials** in n8n:

#### 1. Google Gemini Embedding (Query Auth)
- Node: **Generate Query Embedding**
- Type: `Generic Credential Type` → `Query Auth`
- Name: `key`
- Value: Your Google API key from [AI Studio](https://aistudio.google.com/apikey)

#### 2. Google Gemini Chat Model
- Node: **Google Gemini Chat Model** (under AI Agent)
- Type: `Google PaLM API`
- API Key: Same Google API key

#### 3. Supabase PostgreSQL
- Node: **Query Supabase Properties** (under AI Agent)
- Type: `Postgres`
- Host: Your Supabase host
- Port: `6543` (pooler) or `5432` (direct)
- Database: `postgres`
- User: Your Supabase user
- Password: Your Supabase password
- SSL: `Allow` or `Require`

### Step 7: Test it!

1. Open the **💬 Chat panel** (bottom-right in n8n)
2. Type: `2 BHK in Gachibowli under 90 lakhs`
3. First query → **Cache MISS** (goes through AI Agent, ~3-5s)
4. Same/similar query → **Cache HIT** (instant, ~200ms ⚡)

---

## 🗄️ Redis Cache Schema

Each cached entry is stored as a Redis JSON document:

```json
{
  "query": "2 BHK in Gachibowli under 90 lakhs",
  "embedding": [0.012, -0.045, ...],  // 768-dim float array
  "response": "Here are the top 2 BHK apartments...",
  "intent": "property_search",
  "filters": { "bhk": 2, "locality": "Gachibowli" },
  "created_at": "2026-05-08T12:00:00Z",
  "created_ts": 1778515200
}
```

**Redis Vector Index:**
```
FT.CREATE idx:property_cache ON JSON PREFIX 1 "cache:semantic:"
SCHEMA
  $.query AS query TEXT
  $.response AS response TEXT
  $.intent AS intent TAG
  $.created_ts AS created_ts NUMERIC
  $.embedding AS embedding VECTOR FLAT 6
    TYPE FLOAT32 DIM 768 DISTANCE_METRIC COSINE
```

## 📊 Cache API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/cache/search` | KNN vector similarity search |
| `POST` | `/api/cache/store` | Store query + embedding + response |
| `GET` | `/api/cache/stats` | Cache statistics |
| `DELETE` | `/api/cache/flush` | Flush all cache entries |
| `GET` | `/health` | Health check |
| `GET` | `/docs` | Interactive Swagger UI |

## ⏱️ Latency Metrics

Every response includes performance metrics:

| Metric | Description |
|--------|-------------|
| `embedding_generation_ms` | Time for Gemini embedding API call |
| `cache_lookup_ms` | Time for Redis vector search |
| `retrieval_ms` | Time for AI Agent + DB (0 on cache hit) |
| `total_response_ms` | End-to-end response time |
| `cache_hit` | `true` / `false` |
| `similarity_score` | Cosine similarity of best match |

## 🔧 Cache Configuration

| Setting | Default | Environment Variable |
|---------|---------|---------------------|
| Similarity Threshold | `0.90` | `SIMILARITY_THRESHOLD` |
| Cache TTL | `86400` (24h) | `CACHE_TTL` |
| Vector Dimensions | `768` | — |
| Distance Metric | `COSINE` | — |
| Redis Password | `relai_cache_2024` | `REDIS_PASSWORD` |

## 🛑 Stop Everything

```bash
# Stop n8n
docker stop n8n-local

# Stop Redis + Middleware
docker-compose down
```

## 🧹 Clean Up (remove all data)

```bash
docker stop n8n-local && docker rm n8n-local
docker-compose down --rmi all --volumes
```

## 🔄 Restart Everything

```bash
# Start Redis + Middleware
docker-compose up -d

# Start n8n
docker start n8n-local
```

Then open:
- **n8n**: http://localhost:5678
- **Cache API**: http://localhost:8100/docs
- **RedisInsight**: http://localhost:8001

---

## 📄 License

MIT License — feel free to use, modify, and distribute.

## 👤 Author

Built for Hyderabad real estate search by **Relai AI**.
