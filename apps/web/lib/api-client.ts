import { useAuthStore } from "@/stores/auth-store";
import type { ApiErrorEnvelope, TokenResponse } from "@/types/api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function getCookieValue(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie
    .split("; ")
    .find((row) => row.startsWith(`${encodeURIComponent(name)}=`));
  return match ? decodeURIComponent(match.split("=").slice(1).join("=")) : null;
}

let refreshPromise: Promise<string | null> | null = null;

async function performSingleFlightRefresh(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    try {
      const csrf = getCookieValue("documind_csrf");
      const orgId = useAuthStore.getState().activeOrganizationId;
      const headers: Record<string, string> = {};
      if (csrf) headers["X-CSRF-Token"] = csrf;
      if (orgId) headers["X-Organization-ID"] = orgId;

      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers,
      });
      if (!res.ok) {
        useAuthStore.getState().clearSession();
        return null;
      }
      const data = (await res.json()) as TokenResponse;
      useAuthStore.getState().setSession(data.access_token, data.user);
      return data.access_token;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export interface RequestOptions extends RequestInit {
  skipAuthRetry?: boolean;
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { skipAuthRetry = false, headers: initHeaders, ...rest } = options;
  const state = useAuthStore.getState();

  const headers = new Headers(initHeaders);
  const isFormData = typeof FormData !== "undefined" && rest.body instanceof FormData;
  if (!headers.has("Content-Type") && rest.body && !isFormData) {
    headers.set("Content-Type", "application/json");
  }
  if (state.accessToken) {
    headers.set("Authorization", `Bearer ${state.accessToken}`);
  }
  if (state.activeOrganizationId) {
    headers.set("X-Organization-ID", state.activeOrganizationId);
  }
  const csrf = getCookieValue("documind_csrf");
  if (csrf && rest.method && rest.method !== "GET") {
    headers.set("X-CSRF-Token", csrf);
  }

  let response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers,
    credentials: "include",
  });

  if (response.status === 401 && !skipAuthRetry && !path.startsWith("/auth/")) {
    const newToken = await performSingleFlightRefresh();
    if (newToken) {
      headers.set("Authorization", `Bearer ${newToken}`);
      const nextOrgId = useAuthStore.getState().activeOrganizationId;
      if (nextOrgId) {
        headers.set("X-Organization-ID", nextOrgId);
      }
      const nextCsrf = getCookieValue("documind_csrf");
      if (nextCsrf && rest.method && rest.method !== "GET") {
        headers.set("X-CSRF-Token", nextCsrf);
      }
      response = await fetch(`${API_BASE}${path}`, {
        ...rest,
        headers,
        credentials: "include",
      });
    }
  }

  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    let message = response.statusText || "Request failed";
    try {
      const payload = (await response.json()) as ApiErrorEnvelope;
      if (payload?.error) {
        code = payload.error.code;
        message = payload.error.message;
      }
    } catch {
      // Fallback to status text
    }
    throw new ApiClientError(response.status, code, message);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}
