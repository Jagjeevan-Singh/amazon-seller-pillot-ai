"use client";

import { LockKeyhole } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Button } from "./ui/button";
import { PublicHome } from "./public-site";

const PUBLIC_PATHS = new Set(["/", "/about", "/features", "/privacy-policy", "/privacy", "/terms-of-service", "/terms", "/data-protection", "/security", "/cookie-policy", "/acceptable-use", "/data-deletion", "/contact", "/support"]);

type AuthStatus = { enrolled: boolean; authenticated: boolean; mode: string; role: string | null; username: string | null;
  password_rotation_required: boolean; minimum_password: number };

async function auth<T>(route: string, body?: object) {
  const response = await fetch("/local-api/api/v1/auth/" + route, { cache: "no-store",
    method: body ? "POST" : "GET", headers: body ? { "Content-Type": "application/json", "X-SellerPilot-Auth": "1" } : undefined,
    body: body ? JSON.stringify(body) : undefined });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "SellerPilot authentication is unavailable.");
  }
  return response.json() as Promise<T>;
}

function clearLocalWorkspace() {
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("sellerpilot-") && !["sellerpilot-theme", "sellerpilot-sidebar"].includes(key)) localStorage.removeItem(key);
    }
  } catch { /* Storage is optional. */ }
}

export function AuthGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState(false);
  const [screen, setScreen] = useState<"login" | "register" | "forgot" | "reset">("login");
  const pathname = usePathname();
  const refresh = useCallback(async () => {
    try {
      const next = await auth<AuthStatus>("status");
      if (!next.authenticated) clearLocalWorkspace();
      setStatus(next);
    } catch (error) { setMessage((error as Error).message); setStatus(undefined); }
  }, []);

  useEffect(() => {
    if (PUBLIC_PATHS.has(pathname)) return;
    if (pathname === "/register") setScreen("register");
    if (pathname === "/forgot-password") setScreen("forgot");
    if (pathname === "/reset-password") setScreen("reset");
    const query = new URLSearchParams(window.location.search);
    if (query.get("token")) setScreen("reset");
    void refresh();
    const timer = window.setInterval(refresh, 45_000);
    window.addEventListener("focus", refresh);
    window.addEventListener("sellerpilot-session-expired", refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("sellerpilot-session-expired", refresh);
    };
  }, [pathname, refresh]);

  useEffect(() => {
    if (!status?.authenticated || status.password_rotation_required) return;
    let last = 0;
    const touched = (event: Event) => {
      const stamp = Date.now();
      if (!event.isTrusted || stamp - last < 60_000) return;
      last = stamp;
      void auth("activity", {}).catch(() => refresh());
    };
    window.addEventListener("pointerdown", touched);
    window.addEventListener("keydown", touched);
    return () => {
      window.removeEventListener("pointerdown", touched);
      window.removeEventListener("keydown", touched);
    };
  }, [refresh, status?.authenticated, status?.password_rotation_required]);

  // Keep all hooks registered for public and private routes. Returning before
  // this effect changes hook order when navigation crosses the public/private
  // boundary and causes React error #310 in production builds.
  if (PUBLIC_PATHS.has(pathname)) return pathname === "/" ? <PublicHome /> : <>{children}</>;

  const rotation = status?.password_rotation_required || edit;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    if (fields.confirm_password !== undefined) {
      if (fields.password !== fields.confirm_password && fields.new_password !== fields.confirm_password) {
        setMessage("Passwords do not match.");
        return;
      }
      delete fields.confirm_password;
    }
    setMessage(""); setBusy(true);
    try {
      const route = !status?.enrolled ? "enroll" : rotation ? "password" : screen === "register" ? "register" : screen === "forgot" ? "recovery/request" : screen === "reset" ? "recovery/reset" : "login";
      if (screen === "reset") {
        const query = new URLSearchParams(window.location.search);
        if (query.get("token")) fields.token = query.get("token") as string;
        fields.identifier = fields.identifier || query.get("identifier") || "";
      }
      const result = await auth<{ status?: string; message?: string }>(route, fields);
      setEdit(false);
      if (route === "register" || route === "recovery/request") {
        setMessage(result.message || (route === "register" ? "Account created. An Owner must approve access before sign-in." : "If eligible, recovery instructions are available through the configured channel."));
        setScreen("login");
      } else if (route === "recovery/reset") {
        setMessage("Password reset successfully. Sign in with your new password.");
        window.history.replaceState({}, "", window.location.pathname);
        setScreen("login");
      } else await refresh();
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  async function logout() {
    setMessage(""); setBusy(true);
    try { await auth("logout", {}); }
    catch (error) { setMessage((error as Error).message); }
    finally {
      clearLocalWorkspace();
      setEdit(false);
      await refresh();
      setBusy(false);
    }
  }

  if (status?.authenticated && !rotation) return <>
    <div className="auth-session" aria-label="Signed-in operator">
      <span>{status.username} · {status.role}</span>
      <Button variant="outline" onClick={() => setEdit(true)}>Change password</Button>
      <Button variant="outline" onClick={() => void logout()} disabled={busy}>Sign out</Button>
      {message && <span role="alert">{message}</span>}
    </div>
    {children}
  </>;

  return <main className="auth-page">
    <section className="panel auth-panel">
      <LockKeyhole size={26} aria-hidden="true" />
      <h1>{rotation ? "Change your password" : screen === "register" ? "Create your SellerPilot account" : screen === "forgot" ? "Recover your password" : screen === "reset" ? "Set a new password" : "Sign in to SellerPilot AI"}</h1>
      {!status && !message && <p role="status">Checking the local workspace…</p>}
      {message && <p role="alert">{message}</p>}
      {!status && message && <Button onClick={() => { setMessage(""); void refresh(); }}>Retry connection</Button>}
      {status && !status.enrolled && <form onSubmit={submit} key="enroll">
        <p>Create the first local Owner account. This account protects the SellerPilot workspace; Amazon credentials are configured separately.</p>
        <label>Username<input name="username" autoComplete="username" required maxLength={64} /></label>
        <label>Password<input name="password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>
        <div className="auth-actions"><Button type="submit" disabled={busy}>Create account</Button></div>
      </form>}
      {status?.enrolled && !status.authenticated && screen === "login" && !message && (
        <p role="status">Please sign in to access the dashboard and its features.</p>
      )}
      {status?.enrolled && screen === "register" && <form onSubmit={submit} key="register">
        <p>New users receive limited access until an Owner approves the account.</p>
        <label>Full name<input name="full_name" autoComplete="name" required maxLength={160} /></label>
        <label>Username<input name="username" autoComplete="username" required maxLength={64} /></label>
        <label>Email address<input name="email" type="email" autoComplete="email" required maxLength={320} /></label>
        <label>Password<input name="password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>
        <label>Confirm password<input name="confirm_password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>
        <label className="auth-consent"><input name="accept_terms" type="checkbox" value="true" required /> I accept the <a href="/terms-of-service" target="_blank" rel="noreferrer">Terms of Service</a> and <a href="/privacy-policy" target="_blank" rel="noreferrer">Privacy Policy</a>.</label>
        <input type="hidden" name="policy_version" value="2026-12-11" />
        <div className="auth-actions"><Button type="submit" disabled={busy}>Create account</Button><Button type="button" variant="outline" onClick={() => { setScreen("login"); setMessage(""); }}>Already have an account? Sign in</Button></div>
      </form>}
      {status?.enrolled && screen === "forgot" && <form onSubmit={submit} key="forgot">
        <p>Enter your username or registered email. The response is intentionally generic.</p>
        <label>Username or email<input name="identifier" autoComplete="username" required maxLength={320} /></label>
        <div className="auth-actions"><Button type="submit" disabled={busy}>Request recovery</Button><Button type="button" variant="outline" onClick={() => { setScreen("login"); setMessage(""); }}>Return to sign in</Button></div>
      </form>}
      {status?.enrolled && screen === "reset" && <form onSubmit={submit} key="reset">
        <p>Use the link from your configured SMTP email or enter a one-time local recovery code.</p>
        <label>Username or email<input name="identifier" autoComplete="username" required maxLength={320} /></label>
        {!new URLSearchParams(typeof window === "undefined" ? "" : window.location.search).get("token") && <label>Recovery code<input name="recovery_code" inputMode="text" autoComplete="one-time-code" required maxLength={64} /></label>}
        <label>New password<input name="new_password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>
        <label>Confirm new password<input name="confirm_password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>
        <div className="auth-actions"><Button type="submit" disabled={busy}>Reset password</Button><Button type="button" variant="outline" onClick={() => { setScreen("login"); setMessage(""); }}>Return to sign in</Button></div>
      </form>}
      {status?.enrolled && screen === "login" && <form onSubmit={submit} key={rotation ? "password" : "login"}>
        {status.password_rotation_required && <p>Your password has expired. Enter the current password and choose a new one.</p>}
        {!rotation && <label>Username<input name="username" autoComplete="username" required maxLength={64} /></label>}
        <label>{rotation ? "Current password" : "Password"}<input name="password" type="password" autoComplete="current-password" required maxLength={128} /></label>
        {rotation && <label>New password<input name="new_password" type="password" autoComplete="new-password" required minLength={status.minimum_password} maxLength={128} /></label>}
        <div className="auth-actions">
          <Button type="submit" disabled={busy}>{rotation ? "Update password" : "Sign in"}</Button>
          {edit && !status.password_rotation_required && <Button type="button" variant="outline" onClick={() => { setEdit(false); setMessage(""); }}>Cancel</Button>}
          {status.password_rotation_required && <Button type="button" variant="outline" onClick={() => void logout()}>Sign out</Button>}
        </div>
        {!rotation && <div className="auth-links"><button type="button" onClick={() => { setScreen("forgot"); setMessage(""); }}>Forgot password?</button><button type="button" onClick={() => { setScreen("register"); setMessage(""); }}>Create account</button></div>}
      </form>}
    </section>
  </main>;
}
