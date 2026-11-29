"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { BotCheck } from "@/components/bot-check";
import { readSession } from "@/lib/session";
import { clearFragment, finishSignIn, fragmentValues, messageFrom, postJson, readJson } from "@/lib/signin";
import { DOC_CONTROL_ONLY, HOME, PRODUCT_LOGO, PRODUCT_NAME } from "@/lib/edition";
import { loadEvaluation } from "@/lib/evaluation";

const PLANS = [
  { code: "starter", name: "Starter", price: "$199", detail: "up to 5 people" },
  { code: "business", name: "Business", price: "$499", detail: "up to 25 people" },
  { code: "enterprise", name: "Enterprise", price: "$1,199", detail: "up to 50 people" },
  { code: "custom", name: "Custom", price: "priced by size", detail: "more than 50 people" },
];
// Custom: Enterprise's $1,199 for 50 people plus $22 for each person beyond (as the server).
const customPrice = (people: number) => 1199 + 22 * (Math.max(51, Math.min(5000, Math.round(people) || 51)) - 50);

/** Public sign-up: a new workspace with this person as its owner, then straight in. */
export default function SignupPage() {
  const router = useRouter();
  const [organization, setOrganization] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [bot, setBot] = useState("");
  const [plan, setPlan] = useState("starter");
  const [people, setPeople] = useState("51");

  useEffect(() => {
    if (readSession()?.accessToken) {
      router.replace(HOME as never);
      return;
    }
    // Evaluation copy (Windows installer): the workspace is ready-made; no account to create.
    if (DOC_CONTROL_ONLY) void loadEvaluation().then((e) => e && router.replace("/login" as never));
    // From the website's Sign up page (address fragment, never sent to a server).
    // The address fragment exists only in the browser (after hydration), so it is read here.
    /* eslint-disable react-hooks/set-state-in-effect */
    const given = fragmentValues();
    clearFragment();
    if (given.get("company")) setOrganization(given.get("company") ?? "");
    if (given.get("email")) setEmail(given.get("email") ?? "");
    if (given.get("name")) setName(given.get("name") ?? "");
    const picked = (given.get("plan") || new URLSearchParams(window.location.search).get("plan") || "").toLowerCase();
    if (PLANS.some((p) => p.code === picked)) setPlan(picked);
    const size = given.get("users") || new URLSearchParams(window.location.search).get("users");
    if (size && Number(size) > 50) setPeople(String(Math.round(Number(size))));
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    if (!organization.trim() || !name.trim() || !email.trim()) return setError("Fill in every field.");
    if (password.length < 12) return setError("Use a password of at least 12 characters.");
    if (password !== confirm) return setError("The two passwords are different.");
    setBusy(true);
    try {
      const response = await postJson("/api/v1/auth/signup", {
        organization: organization.trim(),
        name: name.trim(),
        email: email.trim().toLowerCase(),
        password,
        plan,
        plan_users: plan === "custom" ? Math.max(51, Math.round(Number(people)) || 51) : null,
        turnstile_token: bot || null,
      });
      const payload = await readJson(response);
      if (!response.ok) throw new Error(messageFrom(payload, `Sign-up failed (${response.status}).`));
      await finishSignIn(payload);
      router.replace(HOME as never);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to create the account.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="loginPage">
      <section className="loginCard" aria-labelledby="signup-title">
        <div className="loginBrand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={PRODUCT_LOGO} alt={PRODUCT_NAME} width={230} height={40} />
        </div>
        <h1 id="signup-title">Create your account</h1>
        <p>Your own {PRODUCT_NAME} workspace. Every plan includes every feature, billed monthly; moving your data in is free and you can change plans any time.</p>
        <form onSubmit={submit} noValidate data-testid="signup-form">
          <label htmlFor="plan">Plan</label>
          <select id="plan" value={plan} onChange={(e) => setPlan(e.target.value)} disabled={busy} data-testid="signup-plan">
            {PLANS.map((p) => (
              <option key={p.code} value={p.code}>
                {p.name}: {p.price} a month, {p.detail}
              </option>
            ))}
          </select>
          {plan === "custom" ? (
            <>
              <label htmlFor="people">People in your company (51 or more)</label>
              <input id="people" type="number" min={51} max={5000} step={1} value={people} onChange={(e) => setPeople(e.target.value)} disabled={busy} data-testid="signup-people" />
              <p className="loginAlt" data-testid="signup-custom-price">
                ${customPrice(Number(people)).toLocaleString("en-US")} a month
              </p>
            </>
          ) : null}

          <label htmlFor="organization">Business name</label>
          <input id="organization" value={organization} onChange={(e) => setOrganization(e.target.value)} autoComplete="organization" required disabled={busy} />

          <label htmlFor="name">Your name</label>
          <input id="name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" required disabled={busy} />

          <label htmlFor="email">Email</label>
          <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required disabled={busy} />

          <label htmlFor="password">Password (at least 12 characters)</label>
          <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" required minLength={12} disabled={busy} />

          <label htmlFor="confirm">Repeat password</label>
          <input id="confirm" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" required disabled={busy} />

          <BotCheck onToken={setBot} />
          {error ? <div className="loginError" role="alert" aria-live="assertive">{error}</div> : null}
          <button type="submit" disabled={busy}>
            {busy ? "Creating your workspace..." : "Create account"}
          </button>
        </form>
        <p className="loginAlt">
          Already have an account? <Link href={"/login" as never}>Sign in</Link>
        </p>
      </section>
    </main>
  );
}
