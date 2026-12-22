import "server-only";

import { apiErrorMessage } from "@/lib/api-error";

import { headers } from "next/headers";

import { auth } from "@/lib/auth";

/**
 * JWT bridge to the product API. The browser never holds the API token:
 * the server mints a short-lived JWT from the session and calls the API itself.
 */

const API_URL = process.env.API_URL ?? "http://localhost:8000";

/** `code` is the machine-readable reason newer routes send next to `detail` (docs/BYOK-API.md). */
export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number | null; error: string; code: string | null };

export function apiGet<T>(path: string): Promise<ApiResult<T>> {
  return request<T>("GET", path);
}

/** `timeoutMs` for the few calls that wait on a model provider (key verification). */
export function apiPost<T>(path: string, body?: unknown, timeoutMs?: number): Promise<ApiResult<T>> {
  return request<T>("POST", path, body, timeoutMs);
}

export function apiPut<T>(path: string, body: unknown): Promise<ApiResult<T>> {
  return request<T>("PUT", path, body);
}

export function apiDelete(path: string): Promise<ApiResult<void>> {
  return request<void>("DELETE", path);
}

async function request<T>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
  timeoutMs = 10_000,
): Promise<ApiResult<T>> {
  let token: string;
  try {
    ({ token } = await auth.api.getToken({ headers: await headers() }));
  } catch {
    return { ok: false, status: 401, error: "No session", code: null };
  }

  try {
    const res = await fetch(`${API_URL}${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) {
      return { ok: false, status: res.status, ...(await errorDetail(res)) };
    }
    return { ok: true, data: (res.status === 204 ? undefined : await res.json()) as T };
  } catch (err) {
    const reason = err instanceof Error && err.name === "TimeoutError" ? "timed out" : "unreachable";
    return { ok: false, status: null, error: `API ${reason}`, code: null };
  }
}

/** FastAPI puts a human-readable reason in `detail`; fall back to the status text. */
async function errorDetail(res: Response): Promise<{ error: string; code: string | null }> {
  const fallback = res.statusText || "Request failed";
  try {
    const data = (await res.json()) as { detail?: unknown; code?: unknown };
    const code = typeof data.code === "string" ? data.code : null;
    return { error: apiErrorMessage(data.detail) ?? fallback, code };
  } catch {
    // Not JSON.
  }
  return { error: fallback, code: null };
}

export async function apiEvents(path: string, signal: AbortSignal): Promise<Response> {
  let token: string;
  try {
    ({ token } = await auth.api.getToken({ headers: await headers() }));
  } catch {
    return new Response(null, { status: 401 });
  }

  try {
    const upstream = await fetch(`${API_URL}${path}`, {
      headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
      cache: "no-store",
      signal,
    });
    if (!upstream.ok) return new Response(null, { status: upstream.status });
    return new Response(upstream.body, {
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "private, no-store, no-transform",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return new Response(null, { status: 502 });
  }
}
