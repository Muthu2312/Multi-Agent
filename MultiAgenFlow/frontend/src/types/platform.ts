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
  extracted_metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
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
  vector_score: number;
  lexical_score: number;
  combined_score: number;
  metadata_json: Record<string, unknown>;
}

export interface KnowledgeQueryResponse {
  knowledge_base_id: string;
  query: string;
  results: RetrievedChunkCitation[];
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
