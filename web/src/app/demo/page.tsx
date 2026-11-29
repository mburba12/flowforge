"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { BotCheck } from "@/components/bot-check";
import { clearSession } from "@/lib/session";
import { finishSignIn, messageFrom, postJson, readJson } from "@/lib/signin";
import { DEMO_KEY, demoKey } from "@/release/demo";
import { HOME } from "@/lib/edition";

/**
 * "Try the demo" from the website: the visitor gets their own made-up company, already
 * signed in, for 24 hours. The same browser comes straight back to it.
 */
export default function DemoPage() {
  const router = useRouter();
  const [phase, setPhase] = useState<"checking" | "ready" | "starting">(
    "checking",
  );
  const [error, setError] = useState("");
  const [bot, setBot] = useState("");
  const tried = useRef(false);

  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    const key = demoKey();
    (async () => {
      if (key) {
        const response = await postJson("/api/v1/demo/resume", {
          resume_key: key,
        });
        if (response.ok) {
          await enterDemo(await readJson(response));
          router.replace(HOME as never);
          return;
        }
        localStorage.removeItem(DEMO_KEY); // expired: start a new one
      }
      setPhase("ready");
    })().catch(() => setPhase("ready"));
  }, [router]);

  async function start() {
    setError("");
    setPhase("starting");
    try {
      const response = await postJson("/api/v1/demo/start", {
        turnstile_token: bot || null,
      });
      const payload = await readJson(response);
      if (!response.ok)
        throw new Error(
          messageFrom(
            payload,
            `The demo could not start (${response.status}).`,
          ),
        );
      await enterDemo(payload);
      router.replace(HOME as never);
      router.refresh();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "The demo could not start.",
      );
      setPhase("ready");
    }
  }

  return (
    <main className="loginPage">
      <section
        className="loginCard"
        aria-labelledby="demo-title"
        data-testid="demo-start"
      >
        <div className="loginBrand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/krov-workagent-logo.svg"
            alt="Krov WorkAgent"
            width={230}
            height={40}
          />
        </div>
        <h1 id="demo-title">Try Krov WorkAgent</h1>
        {phase === "checking" ? (
          <p>Opening your demo company…</p>
        ) : (
          <>
            <p>
              You get your own demo company, filled with a year of made-up
              customers, sales, stock, payroll and books. Click around, add and
              change anything, and ask Krov AI questions. Nobody else can see
              it, and it is deleted after 24 hours.
            </p>
            <ul className="demoPoints">
              <li>No sign-up and no card needed.</li>
              <li>
                Everything is made up: no emails go out, no money moves, no real
                banks connect.
              </li>
              <li>Coming back in this browser opens the same company again.</li>
            </ul>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void start();
              }}
            >
              <BotCheck onToken={setBot} />
              {error ? (
                <div className="loginError" role="alert" aria-live="assertive">
                  {error}
                </div>
              ) : null}
              <button
                type="submit"
                disabled={phase === "starting"}
                data-testid="demo-start-button"
              >
                {phase === "starting"
                  ? "Opening your demo company…"
                  : "Start the demo"}
              </button>
            </form>
          </>
        )}
        <p className="loginAlt">
          Want your own account? <Link href={"/signup" as never}>Sign up</Link>{" "}
          · <Link href={"/login" as never}>Sign in</Link>
        </p>
      </section>
    </main>
  );
}

async function enterDemo(payload: Record<string, unknown>): Promise<void> {
  const kept = demoKey();
  clearSession(); // a demo never mixes with a real sign-in in this tab
  await finishSignIn(payload);
  const key =
    typeof payload.resume_key === "string" && payload.resume_key
      ? payload.resume_key
      : kept;
  if (key) localStorage.setItem(DEMO_KEY, key);
}
