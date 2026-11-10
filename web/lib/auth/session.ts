/**
 * Encrypted session cookie (A256GCM via `jose`) and the short-lived identity token sent to the API.
 * Works in route handlers, server components and the proxy (no Node-only APIs).
 */

import { EncryptJWT, SignJWT, jwtDecrypt } from "jose";

import { authConfig, type AuthConfig } from "./config";

export const SESSION_COOKIE = "eiq_session";

export interface Session {
  email: string;
  name: string | null;
  local: boolean;
  /** When the session was opened (epoch ms, from the API) - the API signs out sessions older than a password change. */
  since: number;
}

async function key(secret: string): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(secret));
  return new Uint8Array(digest);
}

export async function seal(payload: Record<string, unknown>, secret: string, maxAgeSeconds: number): Promise<string> {
  return new EncryptJWT(payload)
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setIssuedAt()
    .setExpirationTime(Math.floor(Date.now() / 1000) + maxAgeSeconds)
    .encrypt(await key(secret));
}

export async function unseal<T>(token: string | undefined, secret: string): Promise<T | null> {
  if (!token || secret.length < 32) return null;
  try {
    const { payload } = await jwtDecrypt(token, await key(secret));
    return payload as T;
  } catch {
    return null; // expired, tampered or encrypted with an old secret
  }
}

/** The signed-in user from the session cookie value (local mode: the configured local user). */
export async function sessionFromCookie(value: string | undefined, cfg: AuthConfig = authConfig()): Promise<Session | null> {
  if (cfg.mode === "local") return { email: cfg.localUser, name: "Local admin", local: true, since: 0 };
  const data = await unseal<{ email?: string; name?: string | null; since?: number }>(value, cfg.sessionSecret);
  return data?.email ? { email: data.email, name: data.name ?? null, local: false, since: Number(data.since) || 0 } : null;
}

export function cookieOptions(cfg: AuthConfig, maxAgeSeconds: number, path = "/") {
  return {
    httpOnly: true,
    secure: cfg.publicUrl.startsWith("https://"),
    sameSite: "lax" as const,
    path,
    maxAge: maxAgeSeconds,
  };
}

/** Two-minute HS256 token the API verifies (ENGAGEIQ_IDENTITY_SECRET is shared by both servers). */
export async function identityToken(session: Session, cfg: AuthConfig = authConfig()): Promise<string> {
  return new SignJWT({ name: session.name ?? undefined, auth: session.local ? "local" : "password", since: session.since })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(session.email)
    .setIssuer("engageiq-web")
    .setAudience("engageiq-api")
    .setIssuedAt()
    .setExpirationTime("2m")
    .sign(new TextEncoder().encode(cfg.identitySecret));
}

/** Only same-site relative paths may be used as the post-sign-in destination (no open redirects). */
export function safeReturnTo(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return "/";
  return value.startsWith("/api/") ? "/" : value;
}
