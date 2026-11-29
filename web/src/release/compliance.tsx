"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";

import { errorText, get, openFile, post, put, setSignatureHandler, type SignatureRequest } from "./client";
import { useLoad, usePermissions } from "./hooks";
import { reloadSecurity, useSecurity } from "./security";
import { DOC_CONTROL_ONLY } from "@/lib/edition";
import { type Evaluation, loadEvaluation } from "@/lib/evaluation";
import { Badge, Card, Notice, Table } from "./ui";

type Compliance = { part11_enabled: boolean; esign_required: boolean; changed_at: string | null; sealing: boolean };
type HistoryEntry = {
  id: number;
  occurred_at: string;
  table: string;
  record_id: string | null;
  operation: string;
  user: string;
  user_email: string | null;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  reason: string | null;
  row_hash: string;
} & Record<string, unknown>;
type Signature = { id: string; signed_at: string; printed_name: string; email: string; meaning: string; action: string; record_type: string; record_id: string; reason: string | null; signature_hash: string } & Record<string, unknown>;
type Verify = { intact: boolean; entries: number; sealed_entries: number; unsealed_entries: number; seals: number; altered_entries: number; broken_seals: { seal: number; problem: string }[]; last_sealed_at: string | null; checked_at: string };

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
const pretty = (name: string) => name.replace(/_/g, " ");

// ------------------------------------------------------------------ signature dialog
/** Electronic signature (21 CFR 11.50 / 11.200): re-enter password (and code) to sign. */
export function SignatureDialog() {
  const security = useSecurity();
  const [pending, setPending] = useState<{ need: SignatureRequest; resolve: (token: string | null) => void } | null>(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const passwordRef = useRef<HTMLInputElement>(null);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);

  useEffect(() => {
    if (DOC_CONTROL_ONLY) void loadEvaluation().then(setEvaluation);
  }, []);

  useEffect(() => {
    setSignatureHandler(
      (need) =>
        new Promise<string | null>((resolve) => {
          setPassword("");
          setCode("");
          setReason("");
          setError("");
          setPending({ need, resolve });
        }),
    );
    return () => setSignatureHandler(null);
  }, []);
  useEffect(() => {
    if (pending) passwordRef.current?.focus();
  }, [pending]);

  if (!pending) return null;
  const { need } = pending;
  // Evaluation copy only: the signer is one of the ready-made people, so show their password.
  const evalUser = evaluation?.users.find((u) => u.email.toLowerCase() === (security?.email ?? "").toLowerCase());
  const close = (token: string | null) => {
    pending.resolve(token);
    setPending(null);
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await post<{ token: string }>("/api/v1/signatures", {
        record_type: need.record_type,
        record_id: need.record_id,
        action: need.action,
        password,
        code: code.trim() || null,
        reason: reason.trim() || null,
      });
      setPassword("");
      close(result.token);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="signatureBackdrop" role="presentation">
      <form className="signatureDialog" role="dialog" aria-modal="true" aria-labelledby="sign-title" onSubmit={submit} data-testid="signature-dialog">
        <h2 id="sign-title">Electronic signature</h2>
        <p>
          You are signing <b>{pretty(need.record_type)}</b> <code>{need.record_id.slice(0, 8)}</code> with the meaning <b data-testid="signature-meaning">{need.meaning}</b>.
        </p>
        <p className="rwMuted small">
          Signed as {security?.email ?? "you"} on {new Date().toLocaleString()}. Your electronic signature is the legally binding equivalent of your handwritten signature.
        </p>
        {evalUser ? (
          <div className="evalHint" data-testid="evaluation-password">
            <span>
              Evaluation copy: {evalUser.name}&apos;s password is <code>{evalUser.password}</code>
            </span>
            <button type="button" className="rwBtn" onClick={() => setPassword(evalUser.password)}>
              Fill in
            </button>
          </div>
        ) : null}
        <label>
          <span>Password</span>
          <input ref={passwordRef} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required data-testid="signature-password" />
        </label>
        {security?.mfa_enabled ? (
          <label>
            <span>Code from your authenticator app</span>
            <input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required />
          </label>
        ) : null}
        <label>
          <span>Reason or comment (optional)</span>
          <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} data-testid="signature-reason" />
        </label>
        {error ? <Notice kind="error">{error}</Notice> : null}
        <div className="rwActions">
          <button type="submit" className="rwBtn primary" disabled={busy || !password} data-testid="signature-sign">
            {busy ? "Signing…" : `Sign: ${need.meaning}`}
          </button>
          <button type="button" className="rwBtn" onClick={() => close(null)} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}

// ------------------------------------------------------------------ Settings card
export function ComplianceCard() {
  const { can, loaded } = usePermissions();
  const [version, setVersion] = useState(0);
  const status = useLoad(() => get<Compliance>("/api/v1/compliance"), `compliance:${version}`);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const on = Boolean(status.data?.part11_enabled);

  async function change(next: boolean) {
    setBusy(true);
    setMessage(null);
    try {
      await put("/api/v1/compliance", { part11_enabled: next, password });
      setPassword("");
      setMessage({ ok: true, text: next ? "21 CFR Part 11 mode is on." : "21 CFR Part 11 mode is off." });
      setVersion((v) => v + 1);
      reloadSecurity();
    } catch (e) {
      setMessage({ ok: false, text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Compliance: 21 CFR Part 11" testId="compliance-card">
      <p>
        Status: <Badge value={on ? "on" : "off"} />
      </p>
      <p className="rwMuted small">
        For businesses that keep FDA-regulated records. When it is on, this workspace keeps a complete, sealed history of every change (who, when, old and new values, reason), and every approve, post, close, release or reject needs an electronic signature (password, plus your authenticator code if you use one). It is off unless you turn it on; turning it on or off is recorded.
      </p>
      {loaded && can("users.manage") ? (
        <div className="rwActions">
          <input type="password" placeholder="Your password to confirm" aria-label="Your password to confirm" value={password} onChange={(e) => setPassword(e.target.value)} data-testid="compliance-password" />
          <button type="button" className={on ? "rwBtn" : "rwBtn primary"} disabled={busy || !password || status.loading} onClick={() => change(!on)} data-testid="compliance-toggle">
            {on ? "Turn off Part 11 mode" : "Turn on Part 11 mode"}
          </button>
        </div>
      ) : (
        <p className="rwMuted small">Only an owner can change this.</p>
      )}
      {message ? <Notice kind={message.ok ? "ok" : "error"}>{message.text}</Notice> : null}
    </Card>
  );
}

// ------------------------------------------------------------------ Audit trail panels
function Changes({ entry }: { entry: HistoryEntry }) {
  const keys = Array.from(new Set([...Object.keys(entry.old_values ?? {}), ...Object.keys(entry.new_values ?? {})])).filter((k) => !["tenant_id", "updated_at"].includes(k));
  const show = (v: unknown) => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));
  return (
    <ul className="historyChanges">
      {keys.slice(0, 12).map((k) => (
        <li key={k}>
          <b>{pretty(k)}</b>: {entry.operation === "UPDATE" ? (
            <>
              <s>{show(entry.old_values?.[k])}</s> → {show(entry.new_values?.[k])}
            </>
          ) : (
            show((entry.new_values ?? entry.old_values ?? {})[k])
          )}
        </li>
      ))}
      {keys.length > 12 ? <li className="rwMuted">+{keys.length - 12} more fields</li> : null}
    </ul>
  );
}

export function Part11Panels() {
  const status = useLoad(() => get<Compliance>("/api/v1/compliance"), "compliance-audit");
  const [table, setTable] = useState("");
  const [recordId, setRecordId] = useState("");
  const [filters, setFilters] = useState({ table: "", record_id: "" });
  const tables = useLoad(() => get<string[]>("/api/v1/record-history/tables"), "history-tables");
  const history = useLoad(
    () => get<{ items: HistoryEntry[] }>("/api/v1/record-history", { table: filters.table || undefined, record_id: filters.record_id || undefined, limit: 200 }),
    `history:${filters.table}:${filters.record_id}`,
  );
  const signatures = useLoad(() => get<Signature[]>("/api/v1/signatures", { record_id: filters.record_id || undefined }), `signatures:${filters.record_id}`);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  if (status.data && !status.data.part11_enabled && !(history.data?.items.length ?? 0)) {
    return <Notice kind="info">Record history and electronic signatures are part of 21 CFR Part 11 mode, which is off for this workspace. An owner can turn it on in Settings.</Notice>;
  }

  async function check() {
    setChecking(true);
    setError("");
    try {
      setVerify(await get<Verify>("/api/v1/record-history/verify"));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setChecking(false);
    }
  }

  return (
    <>
      <Card
        title="Record history (21 CFR Part 11)"
        testId="record-history"
        aside={
          <div className="rwActions">
            <button type="button" className="rwBtn" onClick={() => window.print()}>
              Print
            </button>
            <button
              type="button"
              className="rwBtn"
              data-testid="history-export"
              onClick={() =>
                openFile(`/api/v1/record-history/export${filters.table || filters.record_id ? `?${new URLSearchParams({ ...(filters.table ? { table: filters.table } : {}), ...(filters.record_id ? { record_id: filters.record_id } : {}) })}` : ""}`, `krov-workagent-record-history-${new Date().toISOString().slice(0, 10)}.csv`, false).catch((e: unknown) => setError(errorText(e)))
              }
            >
              Export (CSV)
            </button>
          </div>
        }
      >
        <p className="rwMuted small">Every create, change and delete, written by the database at server time. Values of passwords, keys and tokens are never stored.</p>
        <form
          className="rwForm rwInlineForm noPrint"
          onSubmit={(e) => {
            e.preventDefault();
            setFilters({ table, record_id: recordId.trim() });
          }}
        >
          <label>
            <span>Record type</span>
            <select value={table} onChange={(e) => setTable(e.target.value)} data-testid="history-table-filter">
              <option value="">All</option>
              {(tables.data ?? []).map((t) => (
                <option key={t} value={t}>
                  {pretty(t)}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>Record id</span>
            <input value={recordId} onChange={(e) => setRecordId(e.target.value)} data-testid="history-record-filter" />
          </label>
          <button type="submit" className="rwBtn primary">
            Show
          </button>
        </form>
        {error ? <Notice kind="error">{error}</Notice> : null}
        <Table<HistoryEntry>
          testId="history-table"
          rows={history.data?.items ?? null}
          loading={history.loading}
          error={history.error}
          empty="No changes recorded yet."
          columns={[
            { key: "occurred_at", label: "When (your time)", render: (e) => when(e.occurred_at) },
            { key: "user", label: "Who", render: (e) => e.user },
            { key: "operation", label: "What", render: (e) => <Badge value={e.operation === "INSERT" ? "created" : e.operation === "UPDATE" ? "changed" : "deleted"} /> },
            { key: "table", label: "Record", render: (e) => `${pretty(e.table)} ${String(e.record_id ?? "").slice(0, 8)}` },
            { key: "new_values", label: "Changes", render: (e) => <Changes entry={e} /> },
            { key: "reason", label: "Reason / signature", render: (e) => e.reason ?? "" },
          ]}
        />
      </Card>
      <Card title="Electronic signatures" testId="signatures">
        <Table<Signature>
          rows={signatures.data}
          loading={signatures.loading}
          error={signatures.error}
          empty="No signatures yet."
          columns={[
            { key: "signed_at", label: "Signed", render: (s) => when(s.signed_at) },
            { key: "printed_name", label: "Name", render: (s) => `${s.printed_name} (${s.email})` },
            { key: "meaning", label: "Meaning", render: (s) => <b>{s.meaning}</b> },
            { key: "record_type", label: "Record", render: (s) => `${pretty(s.record_type)} ${s.record_id.slice(0, 8)}` },
            { key: "reason", label: "Comment", render: (s) => s.reason ?? "" },
            { key: "signature_hash", label: "Fingerprint", render: (s) => <code>{s.signature_hash.slice(0, 16)}…</code> },
          ]}
        />
      </Card>
      <Card
        title="Audit trail integrity"
        testId="history-integrity"
        aside={
          <button type="button" className="rwBtn" onClick={check} disabled={checking} data-testid="history-verify">
            {checking ? "Checking…" : "Check now"}
          </button>
        }
      >
        {!verify ? (
          <p className="rwMuted small">Recomputes the fingerprint of every history entry and every seal, to prove nothing was changed, removed or added.</p>
        ) : verify.intact ? (
          <Notice kind="ok">
            Intact: {verify.entries.toLocaleString()} entries checked, {verify.sealed_entries.toLocaleString()} sealed in {verify.seals} seals{verify.unsealed_entries ? `, ${verify.unsealed_entries} waiting for the next seal (every 5 minutes)` : ""}. Checked {when(verify.checked_at)}.
          </Notice>
        ) : (
          <Notice kind="error">
            NOT intact: {verify.altered_entries} entries changed{verify.broken_seals.length ? `; ${verify.broken_seals.map((b) => b.problem).join("; ")}` : ""}. Report this to your administrator.
          </Notice>
        )}
      </Card>
    </>
  );
}
