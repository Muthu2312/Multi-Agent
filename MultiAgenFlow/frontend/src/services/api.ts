import { useAuthStore } from "@/stores/auth-store";
import type {
  AgentConfigPayload,
  AgentItem,
  AgentTestRunItem,
  AgentVersionItem,
  APIKeyCreated,
  APIKeyItem,
  ApiErrorPayload,
  AuthResponse,
  BuiltinToolItem,
  DashboardMetrics,
  DocumentChunkItem,
  DocumentExtractionItem,
  DocumentItem,
  DocumentStatusItem,
  ExecutionItem,
  ExecutionReportResponse,
  FileProcessingJobItem,
  FileRecordItem,
  FileVersionItem,
  HealthResponse,
  KnowledgeBaseItem,
  KnowledgeQueryResponse,
  LLMProviderItem,
  MCPServerItem,
  MCPServerTestResult,
  MCPToolItem,
  ModelConfigItem,
  Project,
  ProviderTestResult,
  RAGQueryResponse,
  RoleSummary,
  TenantSummary,
  TenantUser,
  ToolExecutionItem,
  UserProfile,
  WorkflowGraphPayload,
  WorkflowItem,
  WorkflowValidationResult,
  WorkflowVersionItem,
  Workspace,
} from "@/types/platform";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000/api/v1";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "API_ERROR") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function parseError(response: Response): Promise<ApiClientError> {
  try {
    const data = (await response.json()) as ApiErrorPayload;
    if (data?.error) {
      let message = data.error.message;
      if (Array.isArray(data.error.details) && data.error.details.length > 0) {
        const detailText = data.error.details
          .map((item: { loc?: Array<string | number>; msg?: string }) => {
            const field = item.loc?.slice(-1)[0];
            return field ? `${String(field)}: ${item.msg || "invalid"}` : item.msg;
          })
          .filter(Boolean)
          .join("; ");
        if (detailText) {
          message = `${message} (${detailText})`;
        }
      }
      return new ApiClientError(message, response.status, data.error.code);
    }
  } catch {
    // fallback below
  }
  return new ApiClientError(`Request failed with status ${response.status}`, response.status);
}

async function tryRefreshTokens(): Promise<string | null> {
  const { tokens, setAuth, clearAuth } = useAuthStore.getState();
  if (!tokens?.refresh_token) return null;

  const res = await fetch(`${API_BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: tokens.refresh_token }),
  });

  if (!res.ok) {
    clearAuth();
    return null;
  }

  const refreshed = (await res.json()) as AuthResponse;
  setAuth(refreshed);
  return refreshed.tokens.access_token;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { skipAuth?: boolean; isFormData?: boolean } = {}
): Promise<T> {
  const { skipAuth, isFormData, headers, ...rest } = options;
  const authHeader: Record<string, string> = {};

  if (!skipAuth) {
    const accessToken = useAuthStore.getState().tokens?.access_token;
    if (accessToken) {
      authHeader.Authorization = `Bearer ${accessToken}`;
    }
  }

  const baseHeaders: Record<string, string> = isFormData
    ? {}
    : { "Content-Type": "application/json" };

  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: {
      ...baseHeaders,
      ...authHeader,
      ...(headers as Record<string, string> | undefined),
    },
  });

  if (response.status === 401 && !skipAuth) {
    const newAccessToken = await tryRefreshTokens();
    if (newAccessToken) {
      const retryResponse = await fetch(`${API_BASE}${path}`, {
        ...rest,
        headers: {
          ...baseHeaders,
          Authorization: `Bearer ${newAccessToken}`,
          ...(headers as Record<string, string> | undefined),
        },
      });
      if (!retryResponse.ok) {
        throw await parseError(retryResponse);
      }
      if (retryResponse.status === 204) return undefined as T;
      return (await retryResponse.json()) as T;
    }
  }

  if (!response.ok) {
    throw await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const authApi = {
  login: (payload: { email: string; password: string; tenant_slug?: string }) =>
    apiRequest<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuth: true,
    }),
  register: (payload: {
    tenant_name: string;
    tenant_slug: string;
    email: string;
    password: string;
    full_name: string;
  }) =>
    apiRequest<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
      skipAuth: true,
    }),
  logout: (refreshToken?: string) =>
    apiRequest<void>("/auth/logout", {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),
  me: () => apiRequest<UserProfile>("/auth/me"),
};

export const healthApi = {
  ready: () => apiRequest<HealthResponse>("/health/ready", { skipAuth: true }),
};

export const metricsApi = {
  dashboard: () => apiRequest<DashboardMetrics>("/metrics/dashboard"),
};

export const workspacesApi = {
  currentTenant: () => apiRequest<TenantSummary>("/tenants/current"),
  listWorkspaces: () => apiRequest<Workspace[]>("/workspaces"),
  createWorkspace: (payload: { name: string; slug: string; description?: string }) =>
    apiRequest<Workspace>("/workspaces", { method: "POST", body: JSON.stringify(payload) }),
  listProjects: (workspaceId?: string) =>
    apiRequest<Project[]>(
      workspaceId ? `/projects?workspace_id=${encodeURIComponent(workspaceId)}` : "/projects"
    ),
  createProject: (payload: {
    workspace_id: string;
    name: string;
    slug: string;
    description?: string;
  }) => apiRequest<Project>("/projects", { method: "POST", body: JSON.stringify(payload) }),
};

export const usersApi = {
  listUsers: () => apiRequest<TenantUser[]>("/users"),
  createUser: (payload: {
    email: string;
    full_name: string;
    password: string;
    role_name: string;
  }) => apiRequest<TenantUser>("/users", { method: "POST", body: JSON.stringify(payload) }),
  assignRole: (userId: string, roleName: string) =>
    apiRequest<TenantUser>(`/users/${userId}/roles`, {
      method: "POST",
      body: JSON.stringify({ role_name: roleName }),
    }),
  listRoles: () => apiRequest<RoleSummary[]>("/roles"),
};

export const apiKeysApi = {
  list: () => apiRequest<APIKeyItem[]>("/api-keys"),
  create: (payload: { name: string; scopes: string[]; expires_in_days?: number }) =>
    apiRequest<APIKeyCreated>("/api-keys", { method: "POST", body: JSON.stringify(payload) }),
  revoke: (id: string) => apiRequest<void>(`/api-keys/${id}`, { method: "DELETE" }),
};

export const filesApi = {
  list: (params?: { project_id?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<FileRecordItem[]>(`/files${suffix}`);
  },
  upload: (formData: FormData) =>
    apiRequest<FileRecordItem>("/files/upload", {
      method: "POST",
      body: formData,
      isFormData: true,
    }),
  versions: (fileId: string) => apiRequest<FileVersionItem[]>(`/files/${fileId}/versions`),
  jobs: (fileId: string) => apiRequest<FileProcessingJobItem[]>(`/files/${fileId}/jobs`),
  reprocess: (fileId: string) =>
    apiRequest<FileProcessingJobItem>(`/files/${fileId}/reprocess`, { method: "POST" }),
  delete: (fileId: string) => apiRequest<void>(`/files/${fileId}`, { method: "DELETE" }),
  presignDownload: (fileId: string) =>
    apiRequest<{ download_url: string; expires_in_seconds: number }>(
      `/files/${fileId}/presign-download`
    ),
  downloadBlob: async (fileId: string, filename: string) => {
    const token = useAuthStore.getState().tokens?.access_token;
    const res = await fetch(`${API_BASE}/files/${fileId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw await parseError(res);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};

export const documentsApi = {
  list: (projectId?: string) =>
    apiRequest<DocumentItem[]>(
      projectId ? `/documents?project_id=${encodeURIComponent(projectId)}` : "/documents"
    ),
  get: (documentId: string) => apiRequest<DocumentItem>(`/documents/${documentId}`),
  status: (documentId: string) =>
    apiRequest<DocumentStatusItem>(`/documents/${documentId}/status`),
  extraction: (documentId: string, includeDoclang = false) =>
    apiRequest<DocumentExtractionItem>(
      `/documents/${documentId}/extraction?include_doclang=${includeDoclang ? "true" : "false"}`
    ),
  chunks: (
    documentId: string,
    params?: { limit?: number; offset?: number; element_type?: string; page_number?: number }
  ) => {
    const qs = new URLSearchParams();
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.offset !== undefined) qs.set("offset", String(params.offset));
    if (params?.element_type) qs.set("element_type", params.element_type);
    if (params?.page_number !== undefined) qs.set("page_number", String(params.page_number));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<DocumentChunkItem[]>(`/documents/${documentId}/chunks${suffix}`);
  },
  reprocess: (documentId: string) =>
    apiRequest<FileProcessingJobItem>(`/documents/${documentId}/reprocess`, { method: "POST" }),
  delete: (documentId: string) =>
    apiRequest<void>(`/documents/${documentId}`, { method: "DELETE" }),
};

export const ragApi = {
  retrieve: (payload: {
    query: string;
    project_id: string;
    knowledge_base_id?: string;
    document_ids?: string[];
    element_types?: string[];
    page_numbers?: number[];
    top_k?: number;
    rerank?: boolean;
  }) =>
    apiRequest<{
      query: string;
      citations: KnowledgeQueryResponse["results"];
      retrieval_latency_ms: number;
      rerank_latency_ms: number;
    }>("/rag/retrieve", { method: "POST", body: JSON.stringify(payload) }),
  query: (payload: {
    query: string;
    project_id: string;
    knowledge_base_id?: string;
    document_ids?: string[];
    element_types?: string[];
    page_numbers?: number[];
    top_k?: number;
    rerank?: boolean;
    model_id?: string;
  }) => apiRequest<RAGQueryResponse>("/rag/query", { method: "POST", body: JSON.stringify(payload) }),
};

export const knowledgeBasesApi = {
  list: (projectId?: string) =>
    apiRequest<KnowledgeBaseItem[]>(
      projectId
        ? `/knowledge-bases?project_id=${encodeURIComponent(projectId)}`
        : "/knowledge-bases"
    ),
  create: (payload: {
    workspace_id: string;
    project_id: string;
    name: string;
    description: string;
    top_k: number;
    similarity_threshold: number;
    rerank_enabled: boolean;
  }) => apiRequest<KnowledgeBaseItem>("/knowledge-bases", { method: "POST", body: JSON.stringify(payload) }),
  attachDocuments: (kbId: string, documentIds: string[]) =>
    apiRequest<KnowledgeBaseItem>(`/knowledge-bases/${kbId}/documents`, {
      method: "POST",
      body: JSON.stringify({ document_ids: documentIds }),
    }),
  detachDocument: (kbId: string, documentId: string) =>
    apiRequest<void>(`/knowledge-bases/${kbId}/documents/${documentId}`, {
      method: "DELETE",
    }),
  query: (kbId: string, payload: { query: string; top_k?: number; rerank?: boolean }) =>
    apiRequest<KnowledgeQueryResponse>(`/knowledge-bases/${kbId}/query`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  delete: (kbId: string) => apiRequest<void>(`/knowledge-bases/${kbId}`, { method: "DELETE" }),
};

export const providersApi = {
  list: () => apiRequest<LLMProviderItem[]>("/model-providers"),
  create: (payload: {
    name: string;
    provider_type: string;
    base_url?: string;
    api_key?: string;
    is_default?: boolean;
    rate_limit_rpm?: number;
  }) => apiRequest<LLMProviderItem>("/model-providers", { method: "POST", body: JSON.stringify(payload) }),
  test: (providerId: string) =>
    apiRequest<ProviderTestResult>(`/model-providers/${providerId}/test`, { method: "POST" }),
  addModel: (
    providerId: string,
    payload: {
      model_name: string;
      display_name: string;
      model_type?: "chat" | "embedding" | "rerank";
      context_window?: number;
      max_output_tokens?: number;
      input_cost_per_1k?: number;
      output_cost_per_1k?: number;
      is_default?: boolean;
    }
  ) =>
    apiRequest<ModelConfigItem>(`/model-providers/${providerId}/models`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteModel: (providerId: string, modelId: string) =>
    apiRequest<void>(`/model-providers/${providerId}/models/${modelId}`, {
      method: "DELETE",
    }),
  delete: (providerId: string) =>
    apiRequest<void>(`/model-providers/${providerId}`, { method: "DELETE" }),
};

export const agentsApi = {
  list: (params?: { project_id?: string; agent_type?: string; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.agent_type) qs.set("agent_type", params.agent_type);
    if (params?.status) qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<AgentItem[]>(`/agents${suffix}`);
  },
  get: (agentId: string) => apiRequest<AgentItem>(`/agents/${agentId}`),
  create: (payload: {
    workspace_id: string;
    project_id: string;
    name: string;
    slug: string;
    description: string;
    agent_type: string;
    config: Partial<AgentConfigPayload>;
  }) => apiRequest<AgentItem>("/agents", { method: "POST", body: JSON.stringify(payload) }),
  update: (
    agentId: string,
    payload: {
      name?: string;
      description?: string;
      agent_type?: string;
      create_new_version?: boolean;
      config?: Partial<AgentConfigPayload>;
    }
  ) => apiRequest<AgentItem>(`/agents/${agentId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  versions: (agentId: string) => apiRequest<AgentVersionItem[]>(`/agents/${agentId}/versions`),
  publish: (agentId: string) =>
    apiRequest<AgentItem>(`/agents/${agentId}/publish`, { method: "POST" }),
  disable: (agentId: string) =>
    apiRequest<AgentItem>(`/agents/${agentId}/disable`, { method: "POST" }),
  clone: (agentId: string, payload: { name: string; slug: string }) =>
    apiRequest<AgentItem>(`/agents/${agentId}/clone`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  test: (agentId: string, payload: { input_payload: Record<string, unknown> }) =>
    apiRequest<AgentTestRunItem>(`/agents/${agentId}/test`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  runs: (agentId: string) => apiRequest<AgentTestRunItem[]>(`/agents/${agentId}/runs`),
  delete: (agentId: string) => apiRequest<void>(`/agents/${agentId}`, { method: "DELETE" }),
};

export const workflowsApi = {
  list: (projectId?: string) =>
    apiRequest<WorkflowItem[]>(
      projectId ? `/workflows?project_id=${encodeURIComponent(projectId)}` : "/workflows"
    ),
  get: (id: string) => apiRequest<WorkflowItem>(`/workflows/${id}`),
  create: (payload: {
    workspace_id: string;
    project_id: string;
    name: string;
    slug: string;
    description: string;
    graph?: Partial<WorkflowGraphPayload>;
  }) => apiRequest<WorkflowItem>("/workflows", { method: "POST", body: JSON.stringify(payload) }),
  update: (
    id: string,
    payload: {
      name?: string;
      description?: string;
      create_new_version?: boolean;
      graph?: WorkflowGraphPayload;
    }
  ) => apiRequest<WorkflowItem>(`/workflows/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  validate: (id: string) =>
    apiRequest<WorkflowValidationResult>(`/workflows/${id}/validate`, { method: "POST" }),
  publish: (id: string) => apiRequest<WorkflowItem>(`/workflows/${id}/publish`, { method: "POST" }),
  versions: (id: string) => apiRequest<WorkflowVersionItem[]>(`/workflows/${id}/versions`),
  rollback: (id: string, versionNumber: number) =>
    apiRequest<WorkflowItem>(`/workflows/${id}/rollback`, {
      method: "POST",
      body: JSON.stringify({ version_number: versionNumber }),
    }),
  execute: (
    id: string,
    payload: { input_payload: Record<string, unknown>; execute_async?: boolean }
  ) =>
    apiRequest<ExecutionItem>(`/workflows/${id}/execute`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  delete: (id: string) => apiRequest<void>(`/workflows/${id}`, { method: "DELETE" }),
};

export const executionsApi = {
  list: (params?: { project_id?: string; workflow_id?: string }) => {
    const qs = new URLSearchParams();
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.workflow_id) qs.set("workflow_id", params.workflow_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiRequest<ExecutionItem[]>(`/executions${suffix}`);
  },
  get: (id: string) => apiRequest<ExecutionItem>(`/executions/${id}`),
  cancel: (id: string) => apiRequest<ExecutionItem>(`/executions/${id}/cancel`, { method: "POST" }),
  retry: (id: string) => apiRequest<ExecutionItem>(`/executions/${id}/retry`, { method: "POST" }),
  replay: (
    id: string,
    payload: { allow_side_effects: boolean; override_inputs?: Record<string, unknown> }
  ) =>
    apiRequest<ExecutionItem>(`/executions/${id}/replay`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  report: (id: string) => apiRequest<ExecutionReportResponse>(`/executions/${id}/report`),
  approve: (id: string, approved: boolean, comment = "") =>
    apiRequest<ExecutionItem>(`/executions/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved, comment }),
    }),
};

export const mcpApi = {
  listServers: (projectId?: string) =>
    apiRequest<MCPServerItem[]>(
      projectId ? `/mcp-servers?project_id=${encodeURIComponent(projectId)}` : "/mcp-servers"
    ),
  createServer: (payload: {
    workspace_id: string;
    project_id: string;
    name: string;
    slug: string;
    description: string;
    transport: "streamable_http" | "sse" | "stdio";
    server_url?: string | null;
    stdio_command?: string | null;
    stdio_args_json?: string[];
    auth_type: "none" | "bearer" | "api_key" | "custom_headers";
    credentials_secret?: string;
    allowlisted: boolean;
    timeout_seconds: number;
    max_retries: number;
    requires_approval: boolean;
  }) =>
    apiRequest<MCPServerItem>("/mcp-servers", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateServer: (
    serverId: string,
    payload: {
      name?: string;
      description?: string;
      server_url?: string;
      credentials_secret?: string;
      allowlisted?: boolean;
      timeout_seconds?: number;
      max_retries?: number;
      requires_approval?: boolean;
      is_enabled?: boolean;
    }
  ) =>
    apiRequest<MCPServerItem>(`/mcp-servers/${serverId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  discoverTools: (serverId: string) =>
    apiRequest<MCPServerTestResult>(`/mcp-servers/${serverId}/discover`, { method: "POST" }),
  testServer: (serverId: string) =>
    apiRequest<MCPServerTestResult>(`/mcp-servers/${serverId}/test`, { method: "POST" }),
  deleteServer: (serverId: string) =>
    apiRequest<void>(`/mcp-servers/${serverId}`, { method: "DELETE" }),
  listTools: (serverId?: string) =>
    apiRequest<MCPToolItem[]>(
      serverId ? `/mcp-tools?server_id=${encodeURIComponent(serverId)}` : "/mcp-tools"
    ),
  updateTool: (
    toolId: string,
    payload: {
      is_enabled?: boolean;
      requires_approval?: boolean;
      timeout_seconds?: number;
      max_retries?: number;
    }
  ) =>
    apiRequest<MCPToolItem>(`/mcp-tools/${toolId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  testMcpTool: (
    toolId: string,
    payload: { arguments: Record<string, unknown>; approval_granted: boolean }
  ) =>
    apiRequest<ToolExecutionItem>(`/mcp-tools/${toolId}/test`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listBuiltinTools: () => apiRequest<BuiltinToolItem[]>("/tools/builtin"),
  testBuiltinTool: (
    toolName: string,
    workspaceId: string,
    projectId: string,
    payload: { arguments: Record<string, unknown>; approval_granted?: boolean }
  ) =>
    apiRequest<ToolExecutionItem>(
      `/tools/builtin/${encodeURIComponent(toolName)}/test?workspace_id=${encodeURIComponent(
        workspaceId
      )}&project_id=${encodeURIComponent(projectId)}`,
      {
        method: "POST",
        body: JSON.stringify({ ...payload, approval_granted: payload.approval_granted ?? true }),
      }
    ),
  listToolExecutions: (projectId?: string) =>
    apiRequest<ToolExecutionItem[]>(
      projectId ? `/tool-executions?project_id=${encodeURIComponent(projectId)}` : "/tool-executions"
    ),
};
