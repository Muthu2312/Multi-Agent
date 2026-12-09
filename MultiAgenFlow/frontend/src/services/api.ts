import { useAuthStore } from "@/stores/auth-store";
import type { ApiErrorPayload, AuthResponse, HealthResponse, UserProfile } from "@/types/platform";

const API_BASE =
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
  options: RequestInit & { skipAuth?: boolean } = {}
): Promise<T> {
  const { skipAuth, headers, ...rest } = options;
  const authHeader: Record<string, string> = {};

  if (!skipAuth) {
    const accessToken = useAuthStore.getState().tokens?.access_token;
    if (accessToken) {
      authHeader.Authorization = `Bearer ${accessToken}`;
    }
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: {
      "Content-Type": "application/json",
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
          "Content-Type": "application/json",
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
