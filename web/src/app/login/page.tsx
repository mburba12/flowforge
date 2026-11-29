"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { readSession } from "@/lib/session";
import { clearFragment, finishSignIn, fragmentValues, messageFrom, postJson, readJson } from "@/lib/signin";
import { DOC_CONTROL_ONLY, HOME, PRODUCT_LOGO, PRODUCT_NAME } from "@/lib/edition";
import { type Evaluation, type EvaluationUser, loadEvaluation } from "@/lib/evaluation";

type Workspace = { slug: string; name: string };

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspace, setWorkspace] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [challenge, setChallenge] = useState("");
  const [code, setCode] = useState("");
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);

  useEffect(() => {
    if (readSession()?.accessToken) {
      router.replace(HOME as never);
      return;
    }
    // Evaluation copy (Windows installer): offer the ready-made people instead of an account.
    if (DOC_CONTROL_ONLY) void loadEvaluation().then(setEvaluation);
    // From the website's Log in page: the email arrives in the address fragment.
    // The address fragment exists only in the browser (after hydration), so it is read here.
    /* eslint-disable react-hooks/set-state-in-effect */
    const given = fragmentValues().get("email");
    clearFragment();
    if (given) {
      setEmail(given);
      passwordRef.current?.focus();
    } else {
      emailRef.current?.focus();
    }
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await postJson("/api/v1/auth/login", {
        email: email.trim().toLowerCase(),
        password,
        ...(workspace ? { tenant_slug: workspace } : {}),
      });
      const payload = await readJson(response);
      const detail = payload.detail as { code?: string; workspaces?: Workspace[] } | undefined;
      if (response.status === 409 && detail?.code === "workspace_required") {
        setWorkspaces(detail.workspaces ?? []);
        setWorkspace(detail.workspaces?.[0]?.slug ?? "");
        throw new Error("This email opens more than one workspace. Choose one and sign in again.");
      }
      if (response.status === 401) throw new Error("The email or password is not right.");
      if (!response.ok) throw new Error(messageFrom(payload, `Sign-in failed (${response.status}).`));
      if (payload.mfa_required && typeof payload.challenge === "string") {
        setChallenge(payload.challenge); // two-step sign-in: ask for the code next
        setPassword("");
        return;
      }
      await finishSignIn(payload);
      router.replace(HOME as never);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }

  async function chooseUser(user: EvaluationUser) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await postJson("/api/v1/auth/login", { email: user.email, password: user.password });
      const payload = await readJson(response);
      if (!response.ok) throw new Error(messageFrom(payload, `Sign-in failed (${response.status}).`));
      await finishSignIn(payload);
      router.replace(HOME as never);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }

  async function submitCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await postJson("/api/v1/auth/mfa", { challenge, code: code.trim() });
      const payload = await readJson(response);
      if (response.status === 401 && /expired/i.test(messageFrom(payload, ""))) {
        setChallenge("");
        setCode("");
        throw new Error("That took too long. Please sign in again.");
      }
      if (!response.ok) throw new Error(messageFrom(payload, "That code is not right."));
      await finishSignIn(payload);
      router.replace(HOME as never);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }

  if (challenge) {
    return (
      <main className="loginPage">
        <section className="loginCard" aria-labelledby="code-title">
          <div className="loginBrand">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={PRODUCT_LOGO} alt={PRODUCT_NAME} width={230} height={40} />
          </div>
          <h1 id="code-title">Enter your code</h1>
          <p>Open your authenticator app and type the 6-digit code for {PRODUCT_NAME}. Lost your phone? Type one of your recovery codes instead.</p>
          <form onSubmit={submitCode} noValidate data-testid="mfa-form">
            <label htmlFor="code">Code</label>
            <input id="code" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required disabled={busy} autoFocus />
            {error ? <div className="loginError" role="alert" aria-live="assertive">{error}</div> : null}
            <button type="submit" disabled={busy || code.trim().length < 6}>
              {busy ? "Checking..." : "Continue"}
            </button>
          </form>
          <p className="loginAlt">
            <button type="button" className="rwLink" onClick={() => { setChallenge(""); setCode(""); setError(""); }}>
              Back to sign in
            </button>
          </p>
        </section>
      </main>
    );
  }

  if (evaluation) {
    return (
      <main className="loginPage">
        <section className="loginCard" aria-labelledby="choose-title" data-testid="evaluation-picker">
          <div className="loginBrand">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={PRODUCT_LOGO} alt={PRODUCT_NAME} width={230} height={40} />
          </div>
          <span className="loginTag">Evaluation copy</span>
          <h1 id="choose-title">Who are you?</h1>
          <p>
            {evaluation.company} is ready with the example documents. Choose a person to start. Approvals need the other
            person: nobody approves their own work.
          </p>
          <div className="evalPeople">
            {evaluation.users.map((user) => (
              <button key={user.email} type="button" className="evalPerson" onClick={() => void chooseUser(user)} disabled={busy}>
                <b>{user.name}</b>
                <span>{user.role}</span>
              </button>
            ))}
          </div>
          {error ? <div className="loginError" role="alert" aria-live="assertive">{error}</div> : null}
          <p className="loginAlt small">
            To switch person, choose Log out. When an electronic signature asks for a password, the dialog shows it (this
            computer only).
          </p>
        </section>
      </main>
    );
  }

  return (
    <main className="loginPage">
      <section className="loginCard" aria-labelledby="login-title">
        <div className="loginBrand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={PRODUCT_LOGO} alt={PRODUCT_NAME} width={230} height={40} />
        </div>
        <span className="loginTag">{DOC_CONTROL_ONLY ? "Controlled documents. Signed decisions." : "One platform. Every business operation."}</span>
        <h1 id="login-title">Sign in</h1>
        <p>Sign in to your {PRODUCT_NAME} workspace.</p>
        <form onSubmit={submit} noValidate>
          <label htmlFor="email">Email</label>
          <input ref={emailRef} id="email" type="email" value={email} onChange={(e) => { setEmail(e.target.value); setWorkspaces([]); setWorkspace(""); }} autoComplete="username" required disabled={busy} />

          <label htmlFor="password">Password</label>
          <div style={{ display: "flex", gap: 8 }}>
            <input ref={passwordRef} id="password" style={{ flex: 1 }} type={showPassword ? "text" : "password"} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required disabled={busy} />
            <button type="button" onClick={() => setShowPassword((value) => !value)} disabled={busy} aria-label={showPassword ? "Hide password" : "Show password"}>
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>

          {workspaces.length > 1 ? (
            <>
              <label htmlFor="workspace">Workspace</label>
              <select id="workspace" value={workspace} onChange={(e) => setWorkspace(e.target.value)} disabled={busy}>
                {workspaces.map((w) => (
                  <option key={w.slug} value={w.slug}>
                    {w.name}
                  </option>
                ))}
              </select>
            </>
          ) : null}

          {error ? <div className="loginError" role="alert" aria-live="assertive">{error}</div> : null}
          <button type="submit" disabled={busy}>
            {busy ? "Signing in..." : "Sign in"}
          </button>
        </form>
        <p className="loginAlt">
          <Link href={"/forgot-password" as never}>Forgot your password?</Link>
        </p>
        <p className="loginAlt">
          New to {PRODUCT_NAME}? <Link href={"/signup" as never}>Create an account</Link>
        </p>
      </section>
    </main>
  );
}
