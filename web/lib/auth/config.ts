/**
 * Sign-in configuration (server-side only - read from environment variables, never sent to the browser).
 *
 * AUTH_MODE=password  People sign in with their work e-mail + password (accounts live in the API's
 *                     database; an admin adds people). Needs AUTH_SECRET and AUTH_URL.
 * AUTH_MODE=local  No sign-in, for this laptop only: everyone using the dashboard is AUTH_LOCAL_USER
 *                  and the API must explicitly allow it (ENGAGEIQ_ALLOW_LOCAL_IDENTITY=true).
 */

export type AuthMode = "password" | "local";

export interface AuthConfig {
  mode: AuthMode;
  publicUrl: string;
  sessionSecret: string;
  identitySecret: string;
  localUser: string;
  allowedDomains: string[];
  sessionHours: number;
}

export function authConfig(): AuthConfig {
  const env = process.env;
  return {
    mode: env.AUTH_MODE === "local" ? "local" : "password",
    publicUrl: (env.AUTH_URL ?? "http://localhost:3000").trim().replace(/\/$/, ""),
    sessionSecret: env.AUTH_SECRET ?? "",
    identitySecret: env.ENGAGEIQ_IDENTITY_SECRET ?? "",
    localUser: (env.AUTH_LOCAL_USER ?? "local.admin@localhost").trim(),
    allowedDomains: (env.AUTH_ALLOWED_DOMAINS ?? "relevantz.com")
      .split(",")
      .map((d) => d.trim().toLowerCase().replace(/^@/, ""))
      .filter(Boolean),
    sessionHours: Number(env.AUTH_SESSION_HOURS ?? 8) || 8,
  };
}

/** Problems that make sign-in impossible - shown on the sign-in page instead of failing obscurely. */
export function configProblems(cfg: AuthConfig = authConfig()): string[] {
  const problems: string[] = [];
  if (cfg.identitySecret.length < 32) problems.push("ENGAGEIQ_IDENTITY_SECRET must be set (32+ characters, same value as the API).");
  if (cfg.mode === "local") return problems;
  if (cfg.sessionSecret.length < 32) problems.push("AUTH_SECRET must be set (32+ random characters).");
  if (!/^https?:\/\//.test(cfg.publicUrl)) problems.push("AUTH_URL must be the public address of the dashboard.");
  return problems;
}

/**
 * Sign-in posts must come from our own pages (blocks cross-site "login CSRF"). Browsers always send
 * Origin on POST fetches; requests without it (non-browser clients) are refused too.
 */
export function sameOrigin(request: Request, cfg: AuthConfig = authConfig()): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  try {
    return new URL(origin).origin === new URL(cfg.publicUrl).origin;
  } catch {
    return false;
  }
}

/** Client IP for rate limiting (Azure App Service sends "ip:port" in X-Forwarded-For). */
export function clientIp(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ?? "";
  const ip = forwarded || request.headers.get("x-real-ip") || "";
  return /^\d+\.\d+\.\d+\.\d+:\d+$/.test(ip) ? ip.split(":")[0] : ip.replace(/^\[|\](:\d+)?$/g, "");
}
