# Database Entity Relationship Diagram & Schema Design

## 1. Design Principles

1. **PostgreSQL 16 + pgvector**: Single ACID-compliant transactional engine with native vector similarity (`vector(1536)` / configurable dimension) and full-text search (`tsvector`).
2. **UUID Primary Keys**: Every entity uses UUIDv4 primary keys to avoid sequential enumeration attacks and support distributed generation.
3. **Tenant Isolation & Row-Level Security (RLS)**: Core multi-tenant tables carry `tenant_id` (and `workspace_id` / `project_id` where scoped). PostgreSQL RLS policies enforce `tenant_id = current_setting('app.current_tenant_id', true)::uuid` when active.
4. **Strict Relational Normalization**: Core entities, foreign keys, statuses, versions, and audit fields use normalized relational columns; `JSONB` is reserved strictly for genuinely dynamic schemas (e.g., node configuration payloads, tool parameter schemas, dynamic metadata).
5. **Alembic Migrations**: Every schema change is tracked via Alembic under `backend/migrations/`.

---

## 2. Entity Relationship Diagram

```mermaid
erDiagram
    tenants ||--o{ users : "contains"
    tenants ||--o{ roles : "defines"
    tenants ||--o{ workspaces : "owns"
    tenants ||--o{ llm_providers : "configures"
    tenants ||--o{ mcp_servers : "registers"
    tenants ||--o{ guardrail_policies : "enforces"
    tenants ||--o{ secrets_metadata : "tracks"
    tenants ||--o{ system_settings : "configures"
    tenants ||--o{ audit_logs : "records"

    users ||--o{ user_roles : "assigned"
    roles ||--o{ user_roles : "granted"
    roles ||--o{ role_permissions : "has"
    permissions ||--o{ role_permissions : "mapped"
    users ||--o{ refresh_sessions : "authenticates"
    users ||--o{ api_keys : "owns"

    workspaces ||--o{ projects : "contains"
    projects ||--o{ agents : "scopes"
    projects ||--o{ workflows : "scopes"
    projects ||--o{ files : "stores"
    projects ||--o{ knowledge_bases : "owns"
    projects ||--o{ executions : "tracks"
    projects ||--o{ evaluations : "evaluates"

    agents ||--o{ agent_versions : "versions"
    agents ||--o{ agent_tools : "binds"
    mcp_tools ||--o{ agent_tools : "linked"
    llm_providers ||--o{ model_configurations : "exposes"
    model_configurations ||--o{ agent_versions : "powers"

    workflows ||--o{ workflow_versions : "versions"
    workflow_versions ||--o{ workflow_nodes : "contains"
    workflow_versions ||--o{ workflow_edges : "connects"

    executions ||--o{ execution_steps : "runs"
    executions ||--o{ execution_events : "emits"
    executions ||--o{ execution_checkpoints : "persists"
    executions ||--o{ tool_executions : "invokes"
    workflow_versions ||--o{ executions : "instantiates"

    files ||--o{ file_versions : "versions"
    files ||--o{ file_processing_jobs : "processes"
    files ||--o{ documents : "extracts"
    documents ||--o{ document_chunks : "chunks"
    document_chunks ||--o{ embeddings : "embeds"
    knowledge_bases ||--o{ knowledge_base_documents : "indexes"
    documents ||--o{ knowledge_base_documents : "attached"

    mcp_servers ||--o{ mcp_tools : "exposes"
    mcp_tools ||--o{ tool_executions : "audited"
```

---

## 3. Core Entity Groups

### A. Identity, Multi-Tenancy & RBAC (Phase 1 & 2)
- **`tenants`**: `id (UUID PK)`, `name`, `slug (UNIQUE)`, `status`, `plan_tier`, `quotas_json (JSONB)`, `created_at`, `updated_at`.
- **`users`**: `id (UUID PK)`, `tenant_id (FK -> tenants)`, `email (UNIQUE per tenant)`, `password_hash (Argon2id)`, `full_name`, `is_active`, `is_superuser`, `last_login_at`, `created_at`, `updated_at`.
- **`roles`**: `id (UUID PK)`, `tenant_id (FK nullable for system roles)`, `name`, `description`, `is_system`, `created_at`.
- **`permissions`**: `id (UUID PK)`, `code (UNIQUE e.g. agent:write)`, `resource`, `action`, `description`.
- **`role_permissions`**: `role_id (FK)`, `permission_id (FK)` (composite PK).
- **`user_roles`**: `id (UUID PK)`, `user_id (FK)`, `role_id (FK)`, `scope_type (tenant|workspace|project)`, `scope_id (UUID nullable)`, `created_at`.
- **`refresh_sessions`**: `id (UUID PK)`, `user_id (FK)`, `token_family_id (UUID)`, `token_hash`, `revoked_at`, `expires_at`, `ip_address`, `user_agent`, `created_at`.
- **`api_keys`**: `id (UUID PK)`, `tenant_id (FK)`, `user_id (FK)`, `name`, `key_prefix`, `key_hash`, `scopes (JSONB)`, `expires_at`, `revoked_at`, `last_used_at`, `created_at`.
- **`workspaces`**: `id (UUID PK)`, `tenant_id (FK)`, `name`, `slug`, `description`, `status`, `created_at`, `updated_at`.
- **`projects`**: `id (UUID PK)`, `tenant_id (FK)`, `workspace_id (FK)`, `name`, `slug`, `description`, `settings_json (JSONB)`, `status`, `created_at`, `updated_at`.

### B. Agents & Model Providers (Phase 3)
- **`llm_providers`**, **`model_configurations`**, **`agents`**, **`agent_versions`**, **`agent_tools`**.

### C. Workflows & Executions (Phase 4 & 5)
- **`workflows`**, **`workflow_versions`**, **`workflow_nodes`**, **`workflow_edges`**, **`executions`**, **`execution_steps`**, **`execution_events`**, **`execution_checkpoints`**.

### D. Files, Documents & Knowledge Bases (Phase 2)
- **`files`**, **`file_versions`**, **`file_processing_jobs`**, **`documents`**, **`document_chunks`**, **`knowledge_bases`**, **`knowledge_base_documents`**, **`embeddings`**.

### E. MCP, Guardrails, Evaluations, Audit & Settings (Phase 6, 7, 8)
- **`mcp_servers`**, **`mcp_tools`**, **`tool_executions`**, **`secrets_metadata`**, **`guardrail_policies`**, **`evaluations`**, **`audit_logs`**, **`system_settings`**.

---

## 4. Indexing & RLS Strategy

- **Composite Tenant Indexes**: `(tenant_id, created_at DESC)`, `(tenant_id, workspace_id, project_id)` on all project-scoped tables.
- **Vector Index**: `HNSW` index on `embeddings.embedding vector_cosine_ops` with `m = 16, ef_construction = 64`.
- **Full-Text Index**: `GIN` index on `to_tsvector('english', document_chunks.content)` for hybrid RAG retrieval.
- **Partitioning-Ready Audit & Event Tables**: `execution_events` and `audit_logs` indexed by `(tenant_id, correlation_id)` and `(tenant_id, created_at DESC)`.
- **Row-Level Security**: Enabled on tenant-scoped tables in PostgreSQL with session GUC `app.current_tenant_id` set per request transaction by the API dependency layer.
