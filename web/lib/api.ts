import "server-only";

import { cookies } from "next/headers";

import { authConfig } from "./auth/config";
import { SESSION_COOKIE, identityToken, sessionFromCookie, type Session } from "./auth/session";
import type { AdminAccess, Me, Portfolio, ProjectDetail, SettingsData } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

function baseUrl(): string {
  return (process.env.ENGAGEIQ_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

/** The signed-in user of the current request (server components and route handlers). */
export async function currentSession(): Promise<Session | null> {
  const store = await cookies();
  return sessionFromCookie(store.get(SESSION_COOKIE)?.value, authConfig());
}

/** Calls the API with the server-side API key and the signed-in user's identity. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const key = process.env.ENGAGEIQ_API_KEY;
  if (key) headers.set("X-API-Key", key);
  const session = await currentSession();
  if (session) headers.set("X-EngageIQ-Identity", await identityToken(session));
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  try {
    return await fetch(`${baseUrl()}${path}`, { ...init, headers, cache: "no-store" });
  } catch (err) {
    throw new ApiError(`EngageIQ API unreachable at ${baseUrl()} (${(err as Error).message})`, 503);
  }
}

async function getJson<T>(path: string): Promise<T> {
  const res = await apiFetch(path);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as T;
}

export const getMe = () => getJson<Me>("/api/me");
export const getPortfolio = () => getJson<Portfolio>("/api/portfolio");
export const getProject = (code: string) => getJson<ProjectDetail>(`/api/projects/${encodeURIComponent(code)}`);
export const getSettings = () => getJson<SettingsData>("/api/settings");
export const getAdminAccess = () => getJson<AdminAccess>("/api/admin/access");
