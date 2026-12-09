# API Module Design (`/api/v1`)

## 1. Conventions & Standards

- **Base Path**: `/api/v1` (OpenAPI 3.1 exposed at `/api/v1/openapi.json` and Swagger UI at `/docs`).
- **Response Envelope**:
  - Single resource / action: direct typed Pydantic payload or `{ "data": ..., "meta": { "correlation_id": "..." } }` consistently documented per endpoint; paginated lists return `{ "items": [...], "total": int, "page": int, "page_size": int, "has_next": bool }`.
  - Errors return RFC-style structured body:
    ```json
    {
      "error": {
        "code": "AUTH_INVALID_CREDENTIALS",
        "message": "Invalid email or password.",
        "correlation_id": "req_01J...",
        "details": null
      }
    }
    ```
- **Correlation ID**: Every request accepts `X-Correlation-ID` (or generates a UUID/ULID) and echoes `X-Correlation-ID` + `X-Request-ID` headers, injected into all structured logs and OTel spans.
- **Idempotency**: Mutating execution/creation endpoints (`POST /executions`, `POST /files/presign`, `POST /mcp-tools/{id}/invoke`) support `Idempotency-Key` header backed by Redis.
- **Rate Limiting**: Per-tenant, per-user, and per-IP sliding-window rate limits enforced via Redis middleware (`X-RateLimit-Limit`, `X-RateLimit-Remaining`).

---

## 2. API Modules Overview

| Module | Prefix | Key Endpoints |
|---|---|---|
| **Health & Telemetry** | `/api/v1/health` | `GET /`, `GET /live`, `GET /ready`, `GET /services` |
| **Authentication** | `/api/v1/auth` | `POST /register`, `POST /login`, `POST /refresh`, `POST /logout`, `GET /me`, `GET /sessions`, `DELETE /sessions/{id}` |
| **Users & Roles** | `/api/v1/users`, `/api/v1/roles` | `GET/POST/PATCH/DELETE /users`, `POST /users/{id}/roles`, `GET /roles`, `GET /permissions` |
| **Tenants, Workspaces, Projects** | `/api/v1/tenants`, `/api/v1/workspaces`, `/api/v1/projects` | Full tenant/workspace/project CRUD + quota inspection |
| **API Keys** | `/api/v1/api-keys` | `GET /`, `POST /` (returns raw secret once), `DELETE /{id}` |
| **Agents & Versions** | `/api/v1/agents`, `/api/v1/agent-versions` | `GET/POST/PATCH/DELETE`, `POST /{id}/clone`, `POST /{id}/publish`, `POST /{id}/disable`, `POST /{id}/test`, `GET /{id}/versions` |
| **Workflows & Versions** | `/api/v1/workflows`, `/api/v1/workflow-versions` | `GET/POST/PATCH/DELETE`, `POST /{id}/validate`, `POST /{id}/publish`, `POST /{id}/rollback`, `GET /{id}/versions` |
| **Executions & Events** | `/api/v1/executions` | `POST /` (start async), `GET /`, `GET /{id}`, `POST /{id}/cancel`, `POST /{id}/retry`, `POST /{id}/replay`, `POST /{id}/approve`, `GET /{id}/stream` (SSE), `WS /{id}/ws`, `GET /{id}/trace`, `GET /{id}/report` |
| **Files & Processing** | `/api/v1/files`, `/api/v1/file-processing` | `POST /presign-upload`, `POST /complete-upload`, `POST /upload`, `GET /`, `GET /{id}`, `GET /{id}/download`, `DELETE /{id}`, `POST /{id}/reprocess`, `GET /{id}/jobs` |
| **Knowledge Bases & Documents** | `/api/v1/knowledge-bases`, `/api/v1/documents` | `GET/POST/PATCH/DELETE /knowledge-bases`, `POST /{id}/documents`, `POST /{id}/query` (retrieval test + citations), `GET /documents/{id}/chunks` |
| **MCP Servers & Tools** | `/api/v1/mcp-servers`, `/api/v1/mcp-tools`, `/api/v1/tool-executions` | `GET/POST/PATCH/DELETE /mcp-servers`, `POST /{id}/test`, `POST /{id}/discover`, `GET /{id}/health`, `PATCH /mcp-tools/{id}`, `POST /mcp-tools/{id}/test`, `GET /tool-executions` |
| **Model Providers** | `/api/v1/model-providers` | `GET/POST/PATCH/DELETE`, `POST /{id}/test`, `POST /{id}/models`, `PUT /{id}/default` |
| **Guardrails** | `/api/v1/guardrails` | `GET/POST/PATCH/DELETE /policies`, `POST /evaluate`, `GET /violations` |
| **Evaluations** | `/api/v1/evaluations` | `GET/POST /datasets`, `POST /runs`, `GET /runs/{id}`, `GET /compare` |
| **Logs, Metrics & Audit** | `/api/v1/logs`, `/api/v1/metrics`, `/api/v1/audit-events` | `GET /logs`, `GET /metrics/dashboard`, `GET /audit-events` |
| **System Administration** | `/api/v1/admin` | `GET/PATCH /settings`, `GET /health/deep`, `GET /quotas`, `PATCH /feature-flags` |
