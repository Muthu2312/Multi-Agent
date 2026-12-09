# Security Threat Model (STRIDE & AI-Specific Controls)

## 1. Security Boundaries

1. **Public Edge -> API Gateway**: Untrusted internet/intranet clients; terminated at Nginx with TLS, body size limits, and rate limiting.
2. **API -> Tenant/Workspace/Project Scope**: Every authenticated identity (`JWT` or `API Key`) binds to `tenant_id` and explicit RBAC scopes; enforced both in FastAPI dependencies and PostgreSQL RLS.
3. **Orchestrator -> Untrusted Data (Files, RAG Chunks, Tool Responses)**: Uploaded files and external MCP/API tool outputs are **untrusted data**, never system instructions.
4. **MCP Gateway -> External/Local Servers**: Outbound calls pass through SSRF/DNS checks, server allowlists, credential isolation, and HITL approval policies.

---

## 2. STRIDE Threat Matrix & Mitigations

| Category | Threat | Impact | Mitigation Controls |
|---|---|---|---|
| **Spoofing** | Stolen or forged JWT / refresh tokens; weak passwords | Unauthorized tenant/agent access | Argon2id password hashing; short-lived JWTs (15 min); rotating refresh tokens with family-reuse revocation; `HttpOnly; Secure; SameSite=Lax` cookies or bearer headers; API keys hashed with SHA-256 + prefix lookup |
| **Tampering** | Cross-tenant IDOR, modified workflow graphs, tampered uploaded files | Data breach or unauthorized workflow execution | Server-side tenant/project scoping on every repository query; PostgreSQL RLS; Pydantic schema validation; SHA-256 checksum verification on MinIO uploads; immutable published agent/workflow versions |
| **Repudiation** | Unattributed destructive actions, prompt changes, or tool calls | Compliance failure, inability to investigate incidents | Immutable `audit_logs` capturing `actor_id`, `tenant_id`, `correlation_id`, `action`, `resource_type`, `resource_id`, `ip_address`, `timestamp` |
| **Information Disclosure** | Secret leakage in logs, UI, or LLM context; cross-tenant RAG leakage | Credential compromise, data exfiltration | Secrets encrypted at rest (Fernet/AES-GCM), never returned in API responses or passed to frontend/LLM prompts; structured log secret redactor; mandatory `tenant_id` + `project_id` + ACL filter inside pgvector queries |
| **Denial of Service** | Infinite workflow loops, huge file uploads, LLM cost exhaustion, slowloris | Service outage or runaway API spend | Graph cycle validator + `max_iterations` + `max_handoffs` + wall-clock timeout; file size & MIME magic-byte checks; Redis token/execution/storage quotas; circuit breakers on LLM & MCP providers |
| **Elevation of Privilege** | Prompt injection in uploaded documents or MCP responses hijacking tool execution; SSRF via MCP/API node | Arbitrary code/tool execution or internal network probing | Strict data/instruction framing; prompt-injection & jailbreak detector in Guardrails; explicit per-agent tool/KB/file allowlists; HITL approval gate for sensitive tools; SSRF IP-blocklist (RFC1918/link-local/metadata `169.254.169.254`) on HTTP/MCP URLs |

---

## 3. Untrusted Content & Prompt Injection Defense

1. **Content Isolation**: Retrieved RAG chunks and tool results are wrapped in structured data delimiters (`<untrusted_context source="...">...</untrusted_context>`) with explicit system-level non-execution instructions.
2. **Pre- & Post-Execution Guardrails**: Scans user input, extracted document text, tool outputs, and model responses against injection heuristics, PII patterns, and secret regexes (API keys, JWTs, private keys).
3. **Least-Privilege Tooling**: An agent can invoke only tools explicitly listed in `agent_tools` and allowed by the active project's policy; MCP Gateway validates arguments against JSON Schema before dispatch.
4. **File Upload Pipeline**: Extension + MIME magic-byte verification -> size quota check -> malware/active-content scan hook -> isolated MinIO bucket key (`tenants/{tenant_id}/projects/{project_id}/files/{file_id}/v{ver}`) -> async sandboxed extraction.
