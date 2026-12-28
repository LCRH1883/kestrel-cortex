// Same-origin (or configurable base) JSON client. Django session cookie + CSRF header.

import { friendlyMessage, isTransient, RECONNECTING, reportDown, reportUp } from "./connection.ts";
import { reportRefused, writeStarted } from "./sessionSignals.ts";

export { isTransient } from "./connection.ts";


let apiBaseOverride: string | undefined;
let csrfCookieName = "csrftoken";

/** Select the session's CSRF cookie before the product makes its first API request. */
export function setCsrfCookieName(name: string): void {
  csrfCookieName = name;
}

function normalizeApiBase(raw: string | undefined | null): string {
  const trimmed = (raw ?? "").trim();
  if (!trimmed || trimmed === "/") return "";
  return trimmed.replace(/\/+$/, "");
}

export function getApiBase(): string {
  if (apiBaseOverride !== undefined) return apiBaseOverride;
  const globalBase = (globalThis as { __CASEORG_API_BASE__?: string }).__CASEORG_API_BASE__;
  return normalizeApiBase(globalBase);
}

export function setApiBase(base: string): void {
  apiBaseOverride = normalizeApiBase(base);
}

/** Build an API URL from a relative path (with or without leading `/` or `/api/`). */
export function apiUrl(path: string): string {
  let clean = path.replace(/^\/+/, "");
  if (clean === "api") {
    clean = "";
  } else if (clean.startsWith("api/")) {
    clean = clean.slice(4).replace(/^\/+/, "");
  }
  const base = getApiBase();
  return clean ? `${base}/api/${clean}` : `${base}/api`;
}

export class ApiError extends Error {
  status: number;
  /** The parsed JSON error body, when there was one (e.g. a 409 with `existing_id`). */
  data?: Record<string, unknown>;

  constructor(status: number, message: string, data?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function csrfToken(): string {
  const prefix = `${csrfCookieName}=`;
  const token = document.cookie.split(";").map((part) => part.trim()).find((part) => part.startsWith(prefix));
  return token ? decodeURIComponent(token.slice(prefix.length)) : "";
}

export function apiDelete(path: string): Promise<void> {
  return api<void>(path, { method: "DELETE" });
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (method !== "GET" && method !== "HEAD") {
    headers.set("X-CSRFToken", csrfToken());
    if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  }
  let res: Response;
  const answered = method === "GET" || method === "HEAD" || path.startsWith("auth/") ? undefined : writeStarted();
  try {
    res = await fetch(apiUrl(path), { ...init, headers, credentials: "same-origin" });
  } catch (err) {
    if (init.signal?.aborted) throw err;
    // No answer at all: the app's server is restarting (the desktop app restarts it by itself).
    reportDown();
    throw new ApiError(0, RECONNECTING, { code: "unreachable" });
  } finally {
    answered?.();
  }
  if (!res.ok) {
    let data: Record<string, unknown> | undefined;
    try {
      data = await res.json();
    } catch {
      /* non-JSON error body: never shown */
    }
    if (isTransient(res.status, data)) reportDown();
    else reportUp();
    if (res.status === 401 || res.status === 403) reportRefused();
    throw new ApiError(res.status, friendlyMessage(res.status, data, res.statusText), data);
  }
  reportUp();
  // 204 No Content (e.g. a DELETE) has no body to read.
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}
