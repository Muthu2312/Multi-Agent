export interface UserProfile {
  id: string;
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superuser: boolean;
  roles: string[];
  permissions: string[];
  last_login_at: string | null;
  created_at: string;
}

export interface TokenBundle {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface AuthResponse {
  tokens: TokenBundle;
  user: UserProfile;
}

export interface ServiceProbeStatus {
  name: string;
  healthy: boolean;
  detail: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  environment: string;
  version: string;
  services: ServiceProbeStatus[];
  metadata: Record<string, unknown>;
}

export interface ApiErrorPayload {
  error?: {
    code: string;
    message: string;
    correlation_id?: string;
    details?: unknown;
  };
}

export interface TenantSummary {
  id: string;
  name: string;
  slug: string;
  status: string;
  plan_tier: string;
  quotas_json: Record<string, number>;
  created_at: string;
}

export interface Workspace {
  id: string;
  tenant_id: string;
  name: string;
  slug: string;
  description: string;
  status: string;
  project_count: number;
  created_at: string;
  updated_at: string;
}

export interface Project {
  id: string;
  tenant_id: string;
  workspace_id: string;
  name: string;
  slug: string;
  description: string;
  settings_json: Record<string, unknown>;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface TenantUser {
  id: string;
  tenant_id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_superuser: boolean;
  roles: string[];
  last_login_at: string | null;
  created_at: string;
}

export interface RoleSummary {
  id: string;
  name: string;
  description: string;
  is_system: boolean;
  permissions: string[];
}

export interface APIKeyItem {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface APIKeyCreated extends APIKeyItem {
  raw_key: string;
}

export interface FileRecordItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  folder_path: string;
  filename: string;
  original_filename: string;
  mime_type: string;
  file_extension: string;
  size_bytes: number;
  checksum_sha256: string;
  storage_bucket: string;
  storage_key: string;
  current_version: number;
  processing_status: string;
  tags_json: string[];
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface FileVersionItem {
  id: string;
  version_number: number;
  size_bytes: number;
  checksum_sha256: string;
  storage_key: string;
  created_at: string;
}

export interface FileProcessingJobItem {
  id: string;
  file_id: string;
  status: string;
  current_stage: string;
  attempt_count: number;
  chunk_size: number;
  chunk_overlap: number;
  error_message: string | null;
  stage_history_json: Array<{ stage: string; status: string; timestamp: string }>;
  metrics_json?: Record<string, unknown>;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface DocumentItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  file_id: string | null;
  title: string;
  doc_type: string;
  status: string;
  word_count: number;
  chunk_count: number;
  extraction_engine?: string | null;
  model_version?: string | null;
  total_pages?: number;
  total_elements?: number;
  table_count?: number;
  processing_duration_ms?: number;
  artifact_key?: string | null;
  extracted_metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface DocumentChunkItem {
  id: string;
  chunk_index: number;
  content: string;
  token_estimate: number;
  page_number?: number | null;
  section_title?: string | null;
  heading_path_json?: string[];
  element_type?: string;
  previous_chunk_id?: string | null;
  next_chunk_id?: string | null;
  metadata_json: Record<string, unknown>;
}

export interface DocumentStatusItem {
  document_id: string;
  file_id: string | null;
  filename: string;
  status: string;
  processing_status: string;
  current_stage: string;
  attempt_count: number;
  extraction_engine: string | null;
  model_version: string | null;
  total_pages: number;
  total_elements: number;
  table_count: number;
  chunk_count: number;
  error_message: string | null;
  stage_history_json: Array<{ stage: string; status: string; timestamp: string }>;
  metrics_json: Record<string, unknown>;
  updated_at: string;
}

export interface DocumentExtractionTable {
  element_id: string;
  page_number: number | null;
  heading_hierarchy?: string[];
  table: {
    headers: string[];
    rows: string[][];
    num_rows: number;
    num_cols: number;
    markdown: string;
    caption?: string | null;
  };
}

export interface DocumentExtractionItem {
  document_id: string;
  title: string;
  doc_type: string;
  extraction_engine: string | null;
  model_version: string | null;
  total_pages: number;
  total_elements: number;
  table_count: number;
  processing_duration_ms: number;
  artifact_key: string | null;
  markdown: string;
  doclang_xml: string | null;
  elements: Array<Record<string, unknown>>;
  tables: DocumentExtractionTable[];
  metadata: Record<string, unknown>;
}

export interface KnowledgeBaseItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  description: string;
  embedding_provider: string;
  chunk_strategy: string;
  chunk_size: number;
  chunk_overlap: number;
  top_k: number;
  similarity_threshold: number;
  rerank_enabled: boolean;
  status: string;
  document_count: number;
  document_ids?: string[];
  created_at: string;
  updated_at: string;
}

export interface RetrievedChunkCitation {
  chunk_id: string;
  document_id: string;
  document_title: string;
  file_id: string | null;
  chunk_index: number;
  content: string;
  page_number?: number | null;
  section_title?: string | null;
  heading_path?: string[];
  element_type?: string;
  vector_score: number;
  lexical_score: number;
  rrf_score?: number;
  rerank_score?: number;
  combined_score: number;
  metadata_json: Record<string, unknown>;
}

export interface KnowledgeQueryResponse {
  knowledge_base_id: string;
  query: string;
  results: RetrievedChunkCitation[];
  retrieval_latency_ms?: number;
  rerank_latency_ms?: number;
}

export interface RAGQueryResponse {
  query: string;
  answer: string;
  grounded: boolean;
  insufficient_evidence: boolean;
  model_used: string | null;
  provider_used: string | null;
  citations: RetrievedChunkCitation[];
  retrieval_latency_ms: number;
  rerank_latency_ms: number;
  generation_latency_ms: number;
  total_tokens: number;
}

export interface DashboardMetrics {
  workspaces_count: number;
  projects_count: number;
  files_count: number;
  file_storage_bytes: number;
  documents_count: number;
  ready_documents_count: number;
  knowledge_bases_count: number;
  users_count: number;
  agents_count: number;
  active_workflows_count: number;
  total_executions_count: number;
  successful_executions_count: number;
  failed_executions_count: number;
}

export interface ModelConfigItem {
  id: string;
  provider_id: string;
  model_name: string;
  display_name: string;
  model_type: string;
  context_window: number;
  max_output_tokens: number;
  input_cost_per_1k: number;
  output_cost_per_1k: number;
  is_default: boolean;
  is_enabled: boolean;
  settings_json: Record<string, unknown>;
  created_at: string;
}

export interface LLMProviderItem {
  id: string;
  tenant_id: string;
  name: string;
  provider_type: string;
  base_url: string | null;
  has_api_key: boolean;
  key_hint: string;
  is_enabled: boolean;
  is_default: boolean;
  rate_limit_rpm: number;
  settings_json: Record<string, unknown>;
  last_health_status: string;
  last_checked_at: string | null;
  models: ModelConfigItem[];
  created_at: string;
}

export interface ProviderTestResult {
  provider_id: string;
  healthy: boolean;
  status: string;
  detail: string;
  discovered_models: string[];
}

export interface AgentConfigPayload {
  system_instructions: string;
  role_responsibilities: string;
  model_config_id: string | null;
  fallback_model_config_id: string | null;
  temperature: number;
  max_tokens: number;
  context_window: number;
  memory_config_json: Record<string, unknown>;
  tool_permissions_json: string[];
  mcp_server_permissions_json: string[];
  knowledge_base_ids_json: string[];
  file_access_json: { mode?: string; file_ids?: string[] };
  input_schema_json: Record<string, unknown>;
  output_schema_json: Record<string, unknown>;
  retry_config_json: { max_retries?: number; backoff_seconds?: number };
  timeout_seconds: number;
  execution_limits_json: { max_iterations?: number; max_cost_usd?: number };
  guardrails_config_json: {
    prompt_injection_check?: boolean;
    pii_redaction?: boolean;
    untrusted_data_isolation?: boolean;
  };
  human_approval_required: boolean;
  ui_graph_json: Record<string, unknown>;
}

export interface AgentVersionItem extends AgentConfigPayload {
  id: string;
  agent_id: string;
  version_number: number;
  status: string;
  published_at: string | null;
  created_at: string;
}

export interface AgentItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  slug: string;
  description: string;
  agent_type: string;
  status: string;
  current_version: number;
  published_version: number | null;
  active_config: AgentVersionItem | null;
  created_at: string;
  updated_at: string;
}

export interface AgentTestRunItem {
  id: string;
  agent_id: string;
  agent_version_id: string;
  correlation_id: string;
  status: string;
  input_payload_json: Record<string, unknown>;
  output_payload_json: Record<string, unknown>;
  context_summary_json: Record<string, unknown>;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  latency_ms: number;
  error_message: string | null;
  logs_json: Array<Record<string, unknown>>;
  started_at: string;
  completed_at: string | null;
}

export type WorkflowNodeType =
  | "start"
  | "end"
  | "agent"
  | "supervisor"
  | "llm"
  | "mcp_tool"
  | "api_request"
  | "file_input"
  | "document_parser"
  | "knowledge_retrieval"
  | "conditional_branch"
  | "router"
  | "parallel_execution"
  | "merge"
  | "loop"
  | "human_approval"
  | "guardrail"
  | "code_execution"
  | "data_transformation"
  | "retry"
  | "error_handler";

export interface WorkflowNodeDTO {
  id?: string;
  node_key: string;
  node_type: WorkflowNodeType;
  label: string;
  position_x: number;
  position_y: number;
  config_json: Record<string, unknown>;
  input_mapping_json: Record<string, unknown>;
  output_mapping_json: Record<string, unknown>;
}

export interface WorkflowEdgeDTO {
  id?: string;
  edge_key: string;
  source_node_key: string;
  target_node_key: string;
  source_handle?: string | null;
  target_handle?: string | null;
  condition_expr?: string | null;
  input_mapping_json: Record<string, unknown>;
  label: string;
}

export interface WorkflowGraphPayload {
  max_iterations: number;
  timeout_seconds: number;
  cycle_policy: "disallow" | "allow_bounded";
  input_schema_json: Record<string, unknown>;
  output_schema_json: Record<string, unknown>;
  graph_metadata_json: Record<string, unknown>;
  nodes: WorkflowNodeDTO[];
  edges: WorkflowEdgeDTO[];
}

export interface WorkflowVersionItem extends WorkflowGraphPayload {
  id: string;
  workflow_id: string;
  version_number: number;
  status: string;
  published_at: string | null;
  created_at: string;
}

export interface WorkflowItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  slug: string;
  description: string;
  status: string;
  current_version: number;
  published_version: number | null;
  active_version: WorkflowVersionItem | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowValidationIssue {
  severity: "error" | "warning";
  code: string;
  message: string;
  node_key?: string | null;
  edge_key?: string | null;
}

export interface WorkflowValidationResult {
  valid: boolean;
  issues: WorkflowValidationIssue[];
}

export interface ExecutionStepItem {
  id: string;
  node_key: string;
  node_type: string;
  agent_id: string | null;
  status: string;
  iteration: number;
  input_payload_json: Record<string, unknown>;
  output_payload_json: Record<string, unknown>;
  total_tokens: number;
  estimated_cost_usd: number;
  duration_ms: number;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface ExecutionEventItem {
  id: string;
  event_type: string;
  node_key: string | null;
  message: string;
  payload_json: Record<string, unknown>;
  created_at: string;
}

export interface ExecutionItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  workflow_id: string;
  workflow_version_id: string;
  correlation_id: string;
  status: string;
  input_payload_json: Record<string, unknown>;
  output_payload_json: Record<string, unknown>;
  state_json: Record<string, unknown>;
  total_tokens: number;
  estimated_cost_usd: number;
  duration_ms: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  steps: ExecutionStepItem[];
  events: ExecutionEventItem[];
  checkpoints?: Array<{
    id: string;
    step_index: number;
    node_key: string;
    state_snapshot_json: Record<string, unknown>;
    created_at: string;
  }>;
}

export interface ExecutionReportResponse {
  execution: ExecutionItem;
  markdown: string;
}

export interface MCPToolItem {
  id: string;
  mcp_server_id: string;
  name: string;
  description: string;
  input_schema_json: Record<string, unknown>;
  is_enabled: boolean;
  requires_approval: boolean;
  timeout_seconds: number;
  max_retries: number;
  created_at: string;
}

export interface MCPServerItem {
  id: string;
  tenant_id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  slug: string;
  description: string;
  transport: "streamable_http" | "sse" | "stdio" | string;
  server_url: string | null;
  stdio_command: string | null;
  stdio_args_json: string[];
  auth_type: "none" | "bearer" | "api_key" | "custom_headers" | string;
  has_credentials: boolean;
  credential_hint: string;
  allowlisted: boolean;
  network_policy_json: Record<string, unknown>;
  timeout_seconds: number;
  max_retries: number;
  requires_approval: boolean;
  is_enabled: boolean;
  health_status: string;
  last_checked_at: string | null;
  tools: MCPToolItem[];
  created_at: string;
}

export interface MCPServerTestResult {
  server_id: string;
  healthy: boolean;
  health_status: string;
  detail: string;
  discovered_tools_count: number;
}

export interface BuiltinToolItem {
  name: string;
  description: string;
  source_type: string;
  input_schema_json: Record<string, unknown>;
}

export interface ToolExecutionItem {
  id: string;
  tenant_id: string;
  project_id: string;
  execution_id: string | null;
  agent_id: string | null;
  mcp_server_id: string | null;
  mcp_tool_id: string | null;
  tool_name: string;
  source_type: string;
  correlation_id: string;
  status: string;
  input_arguments_json: Record<string, unknown>;
  output_payload_json: Record<string, unknown>;
  error_message: string | null;
  duration_ms: number;
  created_at: string;
}
