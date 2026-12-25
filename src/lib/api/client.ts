import { API_URL, USE_MOCK } from "./config";
import { clearToken, getToken } from "@/lib/auth/token";

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status = 0, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

type MockHandler = (path: string, init: RequestInit) => Promise<Response>;

let mockHandler: MockHandler | null = null;

/** Lazily load the development-only mock adapter. Tree-shaken out of production. */
async function getMock(): Promise<MockHandler> {
  if (!mockHandler) {
    const mod = await import("./mock");
    mockHandler = mod.mockFetch;
  }
  return mockHandler;
}

function buildUrl(path: string) {
  if (/^https?:\/\//.test(path)) return path;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return API_URL ? `${API_URL}${normalizedPath}` : normalizedPath;
}

export async function parseError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  let code: string | undefined;
  try {
    const data = await res.json();
    if (typeof data?.detail === "string") message = data.detail;
    else if (typeof data?.message === "string") message = data.message;
    else if (Array.isArray(data?.detail) && data.detail[0]?.msg) message = data.detail[0].msg;
    code = data?.code;
  } catch {
    // response had no JSON body
  }
  return new ApiError(message, res.status, code);
}

function handleUnauthorized(hadToken: boolean) {
  if (!hadToken || typeof window === "undefined") return;
  clearToken();
  window.dispatchEvent(new CustomEvent("twiggy:unauthorized"));
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  token?: string | null;
}

/**
 * Low-level fetch. Uses the mock adapter in development when enabled,
 * otherwise calls FastAPI directly in production or through Next.js in development.
 */
export async function apiFetch(path: string, options: RequestOptions = {}): Promise<Response> {
  const { body, token, headers, ...rest } = options;
  const authToken = token === undefined ? getToken() : token;

  const finalHeaders = new Headers(headers);
  if (body !== undefined && !(body instanceof FormData)) {
    finalHeaders.set("Content-Type", "application/json");
  }
  if (authToken) finalHeaders.set("Authorization", `Bearer ${authToken}`);
  finalHeaders.set("Accept", "application/json");

  const init: RequestInit = {
    ...rest,
    headers: finalHeaders,
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
  };

  if (USE_MOCK) {
    const mock = await getMock();
    const res = await mock(path, init);
    if (res.status === 401) handleUnauthorized(!!authToken);
    return res;
  }

  let res: Response;
  try {
    res = await fetch(buildUrl(path), init);
  } catch {
    throw new ApiError("Cannot reach the server. Check your connection and try again.", 0, "NETWORK");
  }
  if (res.status === 401) handleUnauthorized(!!authToken);
  return res;
}

export async function apiJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await apiFetch(path, options);
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}
