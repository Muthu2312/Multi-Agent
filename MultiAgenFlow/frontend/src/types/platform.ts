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
