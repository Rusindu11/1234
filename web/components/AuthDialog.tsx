"use client";
import { useEffect, useRef, useState, FormEvent } from "react";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { api, err } from "./data";
import { Dialog } from "./Dialog";
interface GIS {
  accounts: {
    id: {
      initialize: (args: {
        client_id: string;
        callback: (r: { credential: string }) => void;
      }) => void;
      renderButton: (el: HTMLElement, opts: Record<string, string>) => void;
    };
  };
}
export function AuthDialog({
  google = "",
  initial = false,
  onClose,
  after,
  admin = false,
}: {
  google?: string;
  initial?: boolean;
  onClose: () => void;
  after: () => Promise<void>;
  admin?: boolean;
}) {
  const [register, setRegister] = useState(initial),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const g = useRef<HTMLDivElement>(null),
    afterRef = useRef(after);
  afterRef.current = after;
  useEffect(() => {
    if (!google || admin) return;
    let active = true;
    const load = () => {
      const gis = (window as Window & { google?: GIS }).google;
      if (!gis || !g.current || !active) return;
      gis.accounts.id.initialize({
        client_id: google,
        callback: async ({ credential }) => {
          try {
            await api("/auth/google", { id_token: credential });
            await afterRef.current();
          } catch (e) {
            setError(err(e));
          }
        },
      });
      gis.accounts.id.renderButton(g.current, {
        theme: "outline",
        shape: "pill",
        size: "large",
      });
    };
    let s = document.querySelector<HTMLScriptElement>("script[data-rs-google]");
    if (!s) {
      s = document.createElement("script");
      s.dataset.rsGoogle = "true";
      s.src = "https://accounts.google.com/gsi/client";
      s.async = true;
      document.head.appendChild(s);
    }
    s.addEventListener("load", load);
    load();
    return () => {
      active = false;
      s?.removeEventListener("load", load);
    };
  }, [google, admin]);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const d = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await api(register ? "/auth/register" : "/auth/login", d);
      await after();
    } catch (e) {
      setError(err(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title={
        admin
          ? "Administrator sign-in"
          : register
            ? "Create your workspace"
            : "Welcome back"
      }
      kicker="RS AI / IDENTITY"
      onClose={onClose}
    >
      <p className="muted">
        {admin
          ? "Enter your password and a fresh authenticator code."
          : register
            ? "One account for your web and Android workspace."
            : "Sign in to sync conversations, creations, and credits."}
      </p>
      <form onSubmit={submit} className="form-stack">
        {register && (
          <label>
            Display name
            <input
              autoFocus
              required
              name="name"
              maxLength={70}
              autoComplete="name"
              placeholder="Your name"
            />
          </label>
        )}
        <label>
          Email address
          <input
            autoFocus={!register}
            name="email"
            type="email"
            autoComplete="email"
            required
            placeholder="you@example.com"
          />
        </label>
        <label>
          Password
          <input
            type="password"
            name="password"
            required
            minLength={register ? 12 : 1}
            maxLength={256}
            autoComplete={register ? "new-password" : "current-password"}
            placeholder={register ? "At least 12 characters" : "Your password"}
          />
        </label>
        {!register &&
          (admin ? (
            <label>
              Authenticator code
              <input
                name="otp"
                inputMode="numeric"
                autoComplete="one-time-code"
                required
                pattern="[0-9]{6}"
              />
            </label>
          ) : (
            <details>
              <summary>Use an admin authenticator code</summary>
              <input
                name="otp"
                aria-label="Authenticator code"
                autoComplete="one-time-code"
                inputMode="numeric"
                placeholder="6-digit MFA code"
              />
            </details>
          ))}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button disabled={busy} className="primary">
          {busy ? "Connecting…" : register ? "Create account" : "Sign in"}
          <ArrowRight size={16} />
        </button>
      </form>
      {!admin && (
        <>
          <div ref={g} className="google-login" />
          <button
            className="text-btn auth-switch"
            onClick={() => {
              setRegister(!register);
              setError("");
            }}
          >
            {register
              ? "Already have an account? Sign in"
              : "New to RS AI? Create an account"}
          </button>
        </>
      )}
      <div className="secure-note">
        <ShieldCheck size={14} /> Secure, private workspace
      </div>
    </Dialog>
  );
}
