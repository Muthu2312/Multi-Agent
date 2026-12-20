# MultiAgentFlow — Enterprise Multi-Agent AI Orchestration Platform

An enterprise-grade, modular, multi-tenant Multi-Agent AI Orchestration Platform built with **Next.js (TypeScript, React Flow, Tailwind CSS, Zustand, TanStack Query, Monaco Editor)**, **FastAPI**, **PostgreSQL + pgvector**, **Redis**, **MinIO**, **Celery**, **LangGraph**, **MCP**, and **OpenTelemetry / Prometheus / Grafana**.

> **Current Implementation Status**: **Phase 1 (Architecture & Foundation)** is implemented and verified. Phases 2–9 are tracked in [docs/IMPLEMENTATION_CHECKLIST.md](docs/IMPLEMENTATION_CHECKLIST.md).

---

## Documentation Index

- **System Architecture & Service Matrix**: [docs/architecture/SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md)
- **Granite Docling V2 Architecture & RAG Docs**:
  - [docs/architecture.md](docs/architecture.md)
  - [docs/granite_docling_integration.md](docs/granite_docling_integration.md)
  - [docs/ingestion_pipeline.md](docs/ingestion_pipeline.md)
  - [docs/chunking_strategy.md](docs/chunking_strategy.md)
  - [docs/retrieval_pipeline.md](docs/retrieval_pipeline.md)
  - [docs/api_reference.md](docs/api_reference.md)
  - [docs/deployment.md](docs/deployment.md)
  - [docs/troubleshooting.md](docs/troubleshooting.md)
- **Database Entity Relationship Diagram**: [docs/architecture/DATABASE_ERD.md](docs/architecture/DATABASE_ERD.md)
- **API Module Design (`/api/v1`)**: [docs/api/API_MODULE_DESIGN.md](docs/api/API_MODULE_DESIGN.md)
- **Security Threat Model (STRIDE)**: [docs/security/SECURITY_THREAT_MODEL.md](docs/security/SECURITY_THREAT_MODEL.md)
- **9-Phase Implementation Roadmap**: [docs/development/IMPLEMENTATION_ROADMAP.md](docs/development/IMPLEMENTATION_ROADMAP.md)
- **Developer Setup Guide**: [docs/development/DEVELOPER_SETUP.md](docs/development/DEVELOPER_SETUP.md)
- **Persistent Implementation Checklist**: [docs/IMPLEMENTATION_CHECKLIST.md](docs/IMPLEMENTATION_CHECKLIST.md)

---

## Quick Start

See [docs/development/DEVELOPER_SETUP.md](docs/development/DEVELOPER_SETUP.md) for both Docker Compose and local development workflows.

```bash
# 1. Copy environment template
cp .env.example .env

# 2. Start full infrastructure & application stack
docker compose up --build -d

# 3. Run database migrations
docker compose exec backend alembic upgrade head
```

Default development login (seeded on backend startup in dev/test):
- Email: `admin@multiagentflow.dev`
- Password: `ChangeMe!12345` (configured via `BOOTSTRAP_ADMIN_PASSWORD` in `.env`)
