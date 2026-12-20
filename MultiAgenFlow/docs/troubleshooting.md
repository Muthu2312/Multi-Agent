# Troubleshooting Guide

## 1. `DOCLING_MODEL_UNAVAILABLE` (`503`)
- **Cause**: `DOCLING_ALLOW_FALLBACK=false` is set in an environment where `docling[vlm]` (`requirements-docling.txt`) is not installed.
- **Fix**: Rebuild worker with `INSTALL_DOCLING=true`, configure `DOCLING_VLM_API_URL` to a remote vLLM server, or set `DOCLING_ALLOW_FALLBACK=true` for deterministic structured fallback.

## 2. `DOCLING_EXTRACTION_TIMEOUT` (`504`)
- **Cause**: Very large or high-DPI scanned PDF exceeded `DOCLING_TIMEOUT` (default `300s`), especially running `granite-docling-v2-2b` on CPU.
- **Fix**: Switch `DOCLING_MODEL_ID` to `ibm-granite/granite-docling-v2-500m`, enable GPU / `DOCLING_VLM_API_URL`, or raise `DOCLING_TIMEOUT` and `CELERY` task time limits.

## 3. Worker Crashes with `E_REDIS_SSL_PARAMS_AND_SCHEME_MISMATCH`
- **Cause**: Upstash Redis (`*.upstash.io`) requires `rediss://` scheme in `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND`.
- **Fix**: `backend/app/core/config.py` and `backend/app/workers/celery_app.py` normalize `.upstash.io` URLs automatically; ensure `REDIS_URL` uses `rediss://default:<TOKEN>@<HOST>:6379/0`.

## 4. `NO_CHAT_MODEL_CONFIGURED` (`422`) on `POST /api/v1/rag/query`
- **Cause**: No active `chat` model exists under **Model Providers** for the tenant.
- **Fix**: Add an OpenAI/Anthropic/Gemini/Ollama provider and register at least one active chat model in **Model Providers** (or use `POST /api/v1/rag/retrieve` for retrieval-only results).

## 5. Inspecting Failed Ingestion Jobs
- Query `GET /api/v1/documents/{document_id}/status` or `GET /api/v1/files/{file_id}/jobs`, or inspect the **Document Intelligence Inspector → Status** tab in `/files`.
