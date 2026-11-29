"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { clearSession } from "@/lib/session";

import { get } from "./client";

/** The visitor's key to come back to their own demo company (kept when signing out). */
export const DEMO_KEY = "krov.demoKey";

export function demoKey(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return localStorage.getItem(DEMO_KEY);
  } catch {
    return null;
  }
}

/** Where to go when the sign-in ends: a demo visitor is signed straight back into their demo. */
export function signInPage(): string {
  return demoKey() ? "/demo" : "/login";
}

function left(expires: string): string {
  const ms = new Date(expires).getTime() - Date.now();
  if (!Number.isFinite(ms) || ms <= 0) return "soon";
  const total = Math.ceil(ms / 60_000);
  const hours = Math.floor(total / 60);
  const minutes = total % 60;
  return hours ? `in ${hours} h${minutes ? ` ${minutes} min` : ""}` : `in ${minutes} min`;
}

/** Shown on every screen of a demo company. */
export function DemoBanner() {
  const router = useRouter();
  const [expires, setExpires] = useState<string | null>(null);
  useEffect(() => {
    get<{ demo: boolean; expires_at?: string | null }>("/api/v1/demo/status")
      .then((s) => setExpires(s.demo ? (s.expires_at ?? "") : null))
      .catch(() => undefined);
  }, []);
  if (expires === null) return null;
  return (
    <div className="demoBanner" data-testid="demo-banner">
      <span>
        <b>Demo company</b> — everything here is made up, only you can see it, and it is deleted {expires ? left(expires) : "after 24 hours"}. Emails,
        payments, real bank connections and account settings are switched off.
      </span>
      <button
        type="button"
        className="rwBtn primary"
        onClick={() => {
          clearSession();
          router.replace("/signup" as never);
        }}
      >
        Get your own account
      </button>
    </div>
  );
}
