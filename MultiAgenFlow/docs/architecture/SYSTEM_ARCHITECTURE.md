# System Architecture & Technology Decisions

## 1. System Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients & Edge"]
        UI["Next.js Frontend (React, TypeScript, Tailwind, shadcn/ui, React Flow, Monaco)"]
        ExtAPI["External SDK / API Consumers"]
    end

    subgraph Gateway["Edge / Ingress Layer"]
        Nginx["Nginx / API Gateway (TLS, Rate Limiting, Routing, WebSocket/SSE Upgrade)"]
    end

    subgraph CoreServices["Application Services (FastAPI Modular Services)"]
        API["Backend API Gateway & Router (/api/v1)"]
        Auth["Auth & RBAC Service (JWT + Refresh Rotation, API Keys, RLS Context)"]
        AgentMgmt["Agent Management Service (Registry, Versioning, Config, Testing)"]
        AgentExec["Agent Execution Service (Isolated Context, Provider Adapters)"]
        WorkflowOrch["Workflow Orchestration Service (LangGraph Engine, Checkpointing, HITL)"]
        FileMgmt["File Management Service (Presigned URLs, Upload Validation, Metadata)"]
        KnowledgeRAG["Knowledge Base / RAG Service (Hybrid Vector + Lexical Retrieval, Rerank)"]
        MCPGateway["MCP Gateway Service (Allowlist, Auth, Policy, Stdio/HTTP Transports)"]
        ToolService["Tool Integration Service (Builtin & Custom Tools, Schema Validation)"]
        LLMService["LLM Provider Management Service (Adapters, Circuit Breaker, Fallback)"]
        Guardrails["Guardrails & Policy Enforcement Service (Injection, PII, Quotas, Approval)"]
        Observability["Logging & Observability Service (OTel, Prometheus, Structured JSON, Audit)"]
    end

    subgraph AsyncWorkers["Distributed Workers & Queue"]
        Broker["Redis Broker / Cache / Ephemeral State / PubSub"]
        IngestionWorker["Celery Ingestion & Security Scan Worker"]
        DocWorker["Celery Document Parser & OCR Worker"]
        EmbedWorker["Celery Chunking & Embedding Worker"]
        ExecWorker["Celery Workflow & Agent Execution Worker"]
    end

    subgraph Storage["Data & Object Storage"]
        PG[("PostgreSQL 16 + pgvector (Relational + Vectors + RLS + LangGraph Checkpoints)")]
        MinIO[("MinIO S3 Object Storage (Tenant/Project Namespaced Buckets)")]
    end

    subgraph Telemetry["Monitoring & Telemetry Stack"]
        OTel["OpenTelemetry Collector"]
        Prom["Prometheus"]
        Grafana["Grafana Dashboards"]
    end

    subgraph External["External Integrations"]
        LLMs["LLM Providers (OpenAI, Anthropic, Gemini, Azure, Ollama, vLLM)"]
        MCPServers["External / Local MCP Servers (GitHub, Slack, SQL, REST, Custom)"]
    end

    UI --> Nginx
    ExtAPI --> Nginx
    Nginx --> API

    API --> Auth
    API --> AgentMgmt
    API --> WorkflowOrch
    API --> FileMgmt
    API --> KnowledgeRAG
    API --> MCPGateway
    API --> LLMService
    API --> Guardrails
    API --> Observability

    WorkflowOrch --> AgentExec
    WorkflowOrch --> Guardrails
    WorkflowOrch --> ExecWorker
    AgentExec --> LLMService
    AgentExec --> KnowledgeRAG
    AgentExec --> MCPGateway
    AgentExec --> ToolService
    AgentExec --> Guardrails

    FileMgmt --> MinIO
    FileMgmt --> PG
    FileMgmt --> Broker
    Broker --> IngestionWorker
    Broker --> DocWorker
    Broker --> EmbedWorker
    Broker --> ExecWorker

    IngestionWorker --> MinIO
    IngestionWorker --> PG
    DocWorker --> MinIO
    DocWorker --> PG
    EmbedWorker --> PG
    EmbedWorker --> LLMService

    Auth --> PG
    Auth --> Broker
    AgentMgmt --> PG
    KnowledgeRAG --> PG
    MCPGateway --> MCPServers
    LLMService --> LLMs

    API --> OTel
    ExecWorker --> OTel
    OTel --> Prom
    Prom --> Grafana
```

---

## 2. Service Responsibility Matrix

| Logical Service | Primary Responsibilities | Key Interfaces / APIs | Data Stores & Dependencies | Health Check |
|---|---|---|---|---|
| **Frontend Service** | Enterprise UI, visual Agent Builder (React Flow), visual Workflow Builder (React Flow), Execution Center (WS/SSE), File/KB/MCP/Admin consoles | HTTP client -> `/api/v1/*`, WS/SSE -> `/api/v1/executions/*/stream` | Browser Zustand store, TanStack Query cache | `GET /api/health` (Next.js route) |
| **Backend API Service** | Versioned REST/WS entrypoint, request validation, correlation IDs, pagination, OpenAPI docs, exception normalization | `/api/v1/*`, `/docs`, `/openapi.json` | Delegates to domain services | `GET /api/v1/health`, `/health/live`, `/health/ready` |
| **Authentication & Authorization Service** | Login, logout, JWT access + rotating refresh tokens, API key hashing/validation, RBAC resolution, PostgreSQL RLS session context | `/api/v1/auth/*`, `/api/v1/users/*`, `/api/v1/roles/*`, `/api/v1/api-keys/*` | PostgreSQL (`users`, `roles`, `sessions`, `api_keys`), Redis (token revocation/rate limit) | DB + Redis ping via readiness |
| **Agent Management Service** | CRUD, versioning, cloning, publishing, disabling, independent sandbox testing, tool/KB binding | `/api/v1/agents/*`, `/api/v1/agent-versions/*` | PostgreSQL (`agents`, `agent_versions`, `agent_tools`) | Included in API readiness |
| **Agent Execution Service** | Builds isolated `ExecutionContext`, enforces tool/KB/file scopes, tracks tokens/cost/latency per run | Internal async runner + `/api/v1/agents/{id}/test` | LLM Provider Service, Knowledge Service, MCP Gateway, Guardrails | Worker & provider probe |
| **Workflow Orchestration Service** | Validates DAG/cycle rules, compiles React Flow graph to LangGraph `StateGraph`, manages checkpoints, HITL pause/resume, replay | `/api/v1/workflows/*`, `/api/v1/executions/*` | PostgreSQL (`workflows`, `executions`, `execution_checkpoints`), Redis Pub/Sub | LangGraph checkpointer + Redis probe |
| **File Management Service** | Presigned MinIO URLs, MIME/size validation, folder/tag metadata, file versioning, RBAC checks | `/api/v1/files/*` | MinIO, PostgreSQL (`files`, `file_versions`), Celery queue | MinIO bucket head check |
| **Document Processing Service** | Async pipeline: scan -> extract (PDF/DOCX/XLSX/OCR/etc.) -> normalize -> chunk -> embed -> index | Celery tasks (`ingestion`, `parsing`, `embedding`) | MinIO, PostgreSQL (`file_processing_jobs`, `documents`, `document_chunks`) | Celery worker inspect ping |
| **Knowledge Base / RAG Service** | KB CRUD, doc attachment, hybrid retrieval (pgvector cosine + full-text), optional reranking, tenant/project ACL enforcement, citations | `/api/v1/knowledge-bases/*` | PostgreSQL + `pgvector` (`knowledge_bases`, `embeddings`), LLM embedding adapters | pgvector extension check |
| **MCP Gateway Service** | MCP server registry, allowlist/SSRF guard, stdio/Streamable-HTTP transport management, tool discovery, credential injection, audited execution | `/api/v1/mcp-servers/*`, `/api/v1/mcp-tools/*` | PostgreSQL (`mcp_servers`, `mcp_tools`, `tool_executions`), Redis (circuit breaker) | Periodic MCP server heartbeat |
| **Tool Integration Service** | Built-in deterministic tools, HTTP/code tool adapters, JSON Schema validation, idempotency checks | `/api/v1/tools/*` | PostgreSQL, Guardrails | Built-in registry check |
| **LLM Provider Management Service** | Provider CRUD, encrypted API keys, model configs, OpenAI/Anthropic/Gemini/Azure/Ollama/vLLM adapters, retries, fallback, circuit breaker | `/api/v1/model-providers/*` | PostgreSQL (`llm_providers`, `model_configurations`), encrypted secret store | Provider test-connection endpoint |
| **Database Service** | ACID relational persistence, pgvector similarity search, Row-Level Security (RLS) tenant isolation, Alembic migrations | SQLAlchemy async engine (`asyncpg`) | PostgreSQL 16 + pgvector | `SELECT 1` + migration head check |
| **MinIO Object Storage Service** | S3-compatible storage with tenant/project namespaces, presigned upload/download, versioned objects | `minio` / `boto3` S3 client | MinIO volumes | `GET /minio/health/live` |
| **Background Worker Service** | Isolated Celery worker pools (`ingestion`, `parsing`, `embedding`, `execution`) for horizontal scaling | Celery app (`backend/app/workers`) | Redis broker, PostgreSQL, MinIO | `celery inspect ping` |
| **Queue & Event Management Service** | Task routing, retry/DLQ policies, real-time execution event streaming via Redis Pub/Sub -> WS/SSE | Redis Streams / Pub/Sub | Redis 7 | `REDIS PING` |
| **Logging & Observability Service** | Structured JSON logs with correlation IDs & secret redaction, OTel spans, Prometheus metrics, Grafana dashboards, audit trails | `/metrics`, `/api/v1/logs/*`, `/api/v1/audit-events/*` | OTel Collector, Prometheus, PostgreSQL (`audit_logs`) | `/metrics` endpoint |
| **Guardrails & Policy Enforcement Service** | Input/output validation, prompt injection & PII/secret detection, token/cost/iteration/handoff quotas, HITL approval gates | `/api/v1/guardrails/*` + inline enforcement hooks | PostgreSQL (`guardrail_policies`), Redis (quota counters) | Policy engine self-check |

---

## 3. Technology & Dependency Decisions

All dependencies are pinned for deterministic builds and security reproducibility.

### Frontend (`frontend/package.json`)
| Technology | Version | Rationale |
|---|---|---|
| **Next.js** | `15.3.3` | App Router, React Server Components, static optimization, built-in routing & proxy support |
| **React / React DOM** | `19.1.0` | Stable React 19 concurrent UI rendering compatible with Next.js 15 |
| **TypeScript** | `5.8.3` | Strict compile-time contracts aligned with backend Pydantic schemas |
| **Tailwind CSS** | `4.1.8` | Utility-first design system with CSS variable theming (dark/light enterprise themes) |
| **shadcn/ui primitives** (`@radix-ui/*`, `class-variance-authority`, `clsx`, `tailwind-merge`) | Pinned | Accessible enterprise primitives (dialogs, drawers, tables, tabs, command palette) |
| **React Flow (`@xyflow/react`)** | `12.6.4` | Interactive visual Agent Builder and Workflow Orchestration node/edge canvas |
| **Zustand** | `5.0.5` | Lightweight client state for canvas state, theme, sidebar, auth session |
| **TanStack Query (`@tanstack/react-query`)** | `5.80.6` | Server state caching, optimistic updates, polling, invalidation |
| **Monaco Editor (`@monaco-editor/react`)** | `4.7.0` | JSON Schema, system prompt, YAML/code node, and policy configuration editor |
| **Lucide React** | `0.511.0` | Crisp consistent enterprise iconography |
| **Vitest + React Testing Library** | `3.2.2` / `16.3.0` | Fast component, store, and interaction unit testing |

### Backend (`backend/requirements.txt`)
| Technology | Version | Rationale |
|---|---|---|
| **Python** | `3.12+` (Docker image `python:3.12-slim`, tested locally on `3.13.5`) | High-performance async runtime, full AI/ML ecosystem compatibility |
| **FastAPI** | `0.115.12` | High-performance ASGI REST & WebSocket/SSE API with OpenAPI 3.1 |
| **Uvicorn** | `0.34.2` | Production ASGI server |
| **Pydantic / pydantic-settings** | `2.11.4` / `2.9.1` | Strict schema validation and typed environment config |
| **SQLAlchemy + asyncpg + aiosqlite** | `2.0.40` / `0.30.0` / `0.21.0` | Async ORM with PostgreSQL production driver and SQLite fast unit-test compatibility |
| **Alembic** | `1.15.2` | Versioned schema and RLS migrations |
| **pgvector** | `0.4.1` | Native PostgreSQL vector column and similarity operators |
| **PyJWT + passlib[argon2] / argon2-cffi + cryptography** | `2.10.1` / `23.1.0` / `45.0.2` | Argon2id password hashing, HS256/RS256 JWT + refresh token rotation, AES-GCM/Fernet credential encryption |
| **LangGraph + LangChain Core** | `0.4.5` / `0.3.60` | Stateful graph orchestration, checkpointing, conditional/parallel branching, HITL interrupts |
| **MCP SDK (`mcp`)** | `1.9.0` | Official Model Context Protocol client/server transport support |
| **Celery + Redis** | `5.5.2` / `6.1.0` | Distributed background task execution and Redis coordination |
| **MinIO (`minio`)** | `7.2.15` | S3-compatible object storage client with presigned URLs |
| **OpenTelemetry + prometheus-client + structlog** | `1.33.1` / `0.22.0` / `25.3.0` | Distributed tracing, Prometheus metrics, structured JSON logs |
| **pytest + pytest-asyncio + httpx** | `8.3.5` / `0.26.0` / `0.28.1` | Comprehensive unit, API, and integration test suite |

### Infrastructure
- **PostgreSQL 16 (`pgvector/pgvector:pg16`)**: Primary relational & vector store with RLS.
- **Redis 7 (`redis:7.4-alpine`)**: Cache, rate limiting, Celery broker, Pub/Sub event bus.
- **MinIO (`minio/minio:RELEASE.2025-04-22T22-12-26Z`)**: S3-compatible object storage.
- **Nginx (`nginx:1.27-alpine`)**: Reverse proxy, TLS termination, WS/SSE upgrade, rate limiting.
- **OpenTelemetry Collector (`otel/opentelemetry-collector-contrib:0.125.0`)**, **Prometheus (`v3.3.1`)**, **Grafana (`11.6.1`)**: Observability stack.

---

## 4. Repository Structure

```text
MultiAgenFlow/
├── frontend/                     # Next.js 15 + TypeScript + Tailwind + React Flow UI
│   ├── src/
│   │   ├── app/                  # App Router pages (all 19 primary nav routes + auth)
│   │   ├── components/           # Shared UI primitives, layout, theme, feedback
│   │   ├── features/             # Domain feature modules (agent-builder, workflow-builder, etc.)
│   │   ├── hooks/                # Custom React & TanStack Query hooks
│   │   ├── services/             # Typed API & WebSocket/SSE clients
│   │   ├── stores/               # Zustand stores (auth, theme, canvas, notifications)
│   │   └── types/                # TypeScript domain contracts
│   ├── tests/                    # Vitest component & integration tests
│   ├── Dockerfile
│   ├── package.json
│   └── tsconfig.json
├── backend/
│   ├── app/
│   │   ├── api/                  # Versioned REST & WS/SSE routers (v1)
│   │   ├── core/                 # Settings, DB, Redis, MinIO, logging, middleware, exceptions
│   │   ├── domain/               # Domain value objects, enums, state machines
│   │   ├── models/               # SQLAlchemy ORM models
│   │   ├── schemas/              # Pydantic request/response DTOs
│   │   ├── repositories/         # Data access layer with tenant isolation
│   │   ├── services/             # Application business services
│   │   ├── agents/               # Agent definitions, runner, context isolation
│   │   ├── orchestration/        # LangGraph supervisor/worker engine & checkpointing
│   │   ├── workflows/            # Graph validator, compiler, node handlers
│   │   ├── files/                # Presigned URLs, MIME/security scan, parsers, chunkers
│   │   ├── rag/                  # Knowledge base, hybrid retrieval, reranking, citations
│   │   ├── mcp/                  # MCP Gateway, transports, discovery, allowlists
│   │   ├── tools/                # Built-in & custom tool registry
│   │   ├── guardrails/           # Policy engine, injection/PII/secret/quota checks
│   │   ├── security/             # Auth, JWT, refresh rotation, RBAC, encryption, redaction
│   │   ├── observability/        # Structlog, OTel instrumentation, Prometheus metrics
│   │   └── workers/              # Celery app & task queues (ingestion, parsing, embedding, exec)
│   ├── migrations/               # Alembic migrations
│   ├── tests/                    # Pytest unit, API, DB, auth, and integration suites
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── requirements.txt
├── infrastructure/
│   ├── docker/                   # Dockerfiles & postgres init scripts
│   ├── nginx/                    # API gateway / reverse proxy configs
│   ├── prometheus/               # Scrape configs & alert rules
│   ├── grafana/                  # Provisioned datasources & dashboards
│   ├── otel/                     # OTel collector pipeline config
│   └── kubernetes/               # Base K8s manifests / Kustomize overlays
├── shared/
│   ├── contracts/                # Shared JSON schemas (node types, execution context, events)
│   └── schemas/                  # Cross-service schema specifications
├── docs/
│   ├── architecture/             # System architecture & Database ERD
│   ├── api/                      # REST & WS/SSE API module design
│   ├── deployment/               # Local, staging, production, backup/restore guides
│   ├── security/                 # STRIDE threat model & hardening guide
│   ├── development/              # Developer setup & 9-phase roadmap
│   └── IMPLEMENTATION_CHECKLIST.md
├── scripts/                      # Seed, migration, healthcheck, dev runner scripts
├── data/documents/               # Realistic sample documents for validation
├── legacy_v1/                    # Archived initial v1 prototype
├── docker-compose.yml
├── .env.example
├── Makefile
└── README.md
```
