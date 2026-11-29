"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { AppIcon } from "@/components/app-icon";
import { PUBLIC_ROUTES } from "@/components/auth-boundary";
import { ALWAYS_SHOWN, labelOf, navGroups } from "@/lib/modules";
import { clearSession } from "@/lib/session";
import { SectionFiles } from "@/release/files";
import { post } from "@/release/client";
import { useHidden, waitForPreferenceSaves } from "@/release/hooks";
import { SignatureDialog } from "@/release/compliance";
import { DemoBanner } from "@/release/demo";
import { KrovAI } from "@/release/krov-ai";
import { AccountGate, resetSecurity } from "@/release/security";
import { DOC_CONTROL_ONLY, HOME, PRODUCT_LOGO, PRODUCT_NAME } from "@/lib/edition";

/** Signed-in chrome: grouped sidebar (specialist tools folded away) and a slim top bar. */
export function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const { isHidden } = useHidden();
  if (PUBLIC_ROUTES.has(path) || path.startsWith("/connections/")) return <>{children}</>;
  const current = path.startsWith("/modules/") ? path.split("/")[2] : "";
  const inMoreTools = navGroups.some((g) => g.collapsed && g.items.some(([slug]) => slug === current));

  return (
    <div className={open ? "shell navOpen" : "shell"}>
      <aside className="side">
        <Link className="brand" href={HOME as never} onClick={() => setOpen(false)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img className="brandLogo" src={PRODUCT_LOGO} alt={PRODUCT_NAME} width={172} height={30} />
        </Link>
        <nav aria-label="Main">
          {navGroups.map((group, index) => {
            const visible = group.items.filter(([slug]) => ALWAYS_SHOWN.has(slug) || slug === current || !isHidden(`nav:${slug}`));
            if (!visible.length) return null;
            const links = visible.map(([slug, label, icon]) => {
              const href = `/modules/${slug}`;
              return (
                <Link
                  key={slug}
                  className={current === slug ? "active" : ""}
                  aria-current={current === slug ? "page" : undefined}
                  href={href as never}
                  onClick={() => setOpen(false)}
                >
                  <AppIcon name={icon} />
                  <span>{label}</span>
                </Link>
              );
            });
            if (group.collapsed) {
              return (
                <details key={index} className="navMore" open={inMoreTools || undefined}>
                  <summary>{group.label}</summary>
                  {links}
                </details>
              );
            }
            return (
              <div key={index} className="navGroup">
                {group.label ? <span className="navLabel">{group.label}</span> : null}
                {links}
              </div>
            );
          })}
        </nav>
      </aside>
      <div className="main">
        <header>
          <button type="button" className="navToggle" aria-label="Menu" onClick={() => setOpen((o) => !o)}>
            ☰
          </button>
          <b className="topTitle">{current ? labelOf(current) : PRODUCT_NAME}</b>
          <SectionFiles key={current} section={current} />
          <button
            type="button"
            onClick={async () => {
              await waitForPreferenceSaves(); // finish saving screen choices first
              await post("/api/v1/auth/logout").catch(() => undefined); // end it on the server too
              resetSecurity();
              clearSession();
              router.replace("/login" as never);
              router.refresh();
            }}
          >
            Log out
          </button>
        </header>
        <DemoBanner />
        <AccountGate>{children}</AccountGate>
        <SignatureDialog />
        {DOC_CONTROL_ONLY ? null : <KrovAI />}
      </div>
      {open ? <div className="navScrim" onClick={() => setOpen(false)} /> : null}
    </div>
  );
}
