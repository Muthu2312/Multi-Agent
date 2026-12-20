# Deployment Guide (CPU & GPU Configurations)

## Local Docker Compose Stack

Services in `docker-compose.yml`:
- `postgres` (`pgvector/pgvector:pg16`), `redis` (`redis:7.4-alpine`), `minio`, `backend` (FastAPI), `worker` (Celery), `frontend` (Next.js 15), `nginx`, `otel-collector`, `prometheus`, `grafana`.
- Persistent `docling_cache` volume mounted at `/var/cache/docling` inside `worker`.

### 1. Lightweight / CPU Mode (Default)
Suitable for local development or CPU-only hosts (uses `ibm-granite/granite-docling-v2-500m` when `INSTALL_DOCLING=true`, or fast structured fallback when `INSTALL_DOCLING=false` and `DOCLING_ALLOW_FALLBACK=true`):

```bash
# Build standard stack
docker compose up --build -d

# Or build worker with full Docling + CPU PyTorch runtime
INSTALL_DOCLING=true DOCLING_ENABLE_GPU=false DOCLING_MODEL_ID=ibm-granite/granite-docling-v2-500m docker compose up --build -d
```

### 2. GPU Mode (`granite-docling-v2-2b` / High Throughput)
The 2B model (`ibm-granite/granite-docling-v2-2b`) requires a CUDA GPU (recommended >= 8 GB VRAM) or a dedicated vLLM inference server:

- **Option A — In-Worker CUDA**:
  - Build worker with standard PyPI CUDA PyTorch (`DOCLING_TORCH_INDEX=https://download.pytorch.org/whl/cu124`) and `INSTALL_DOCLING=true`.
  - Set `DOCLING_MODEL_ID=ibm-granite/granite-docling-v2-2b`, `DOCLING_DEVICE=cuda`, `DOCLING_ENABLE_GPU=true`, `WORKER_CONCURRENCY=1` (prevents VRAM OOM across forked workers).
- **Option B — Remote vLLM / API Inference (Recommended for Production APIs)**:
  - Host Granite Docling V2 on a GPU vLLM server exposing OpenAI-compatible `/v1/chat/completions`.
  - Keep `backend` and `worker` CPU-only and configure:
    ```env
    DOCLING_VLM_API_URL=https://your-vlm-host/v1/chat/completions
    DOCLING_VLM_API_KEY=<secret>
    DOCLING_MODEL_ID=ibm-granite/granite-docling-v2-2b
    ```

### 3. Database Migrations
```bash
docker compose exec backend alembic upgrade head
```
Applies migrations through `0006_granite_docling_rag`.
