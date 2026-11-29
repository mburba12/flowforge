"use client";

import { useEffect, useMemo, useState } from "react";

import { errorText, get, list, request, type Row } from "./client";
import { bodyFields, convert, recordLabel, type Catalog, type Field, type Operation } from "./operations";
import { announceRecordsChanged } from "./hooks";
import { Card, Notice } from "./ui";

/**
 * Import the rows of an uploaded spreadsheet (CSV or Excel) as records in any section:
 * pick what each row creates, match columns to fields (or "None", or one value for every
 * row), check the preview, import. Each row goes through the same API, checks and
 * permissions as typing it in, and every one is in the audit trail.
 */

type Table = { filename: string; columns: string[]; rows: string[][]; truncated: boolean };
type Source = { kind: "none" } | { kind: "column"; index: number } | { kind: "fixed"; value: string };
type Result = { done: number; failed: { row: number; message: string }[] };

// Sections whose records are created by another section's operations.
const ALSO: Record<string, string[]> = {
  orders: ["ar"],
  crm: ["ar", "master-data"],
  ap: ["master-data"],
  ar: ["master-data"],
  inventory: ["commerce"],
  commerce: ["inventory"],
  workforce: ["talent", "payroll"],
  payroll: ["workforce"],
  finance: ["finance-advanced"],
  "finance-advanced": ["finance"],
  entities: ["master-data"],
  "master-data": ["entities"],
  documents: [],
};

const norm = (s: string) => s.toLowerCase().replace(/_id$/, "").replace(/[^a-z0-9]/g, "");

/** Operations that create one record from flat fields (what a spreadsheet row can hold). */
function creators(operations: Operation[]): { op: Operation; fields: Field[] }[] {
  const out: { op: Operation; fields: Field[] }[] = [];
  for (const op of operations) {
    if (op.method !== "POST" || op.parameters.some((p) => p.in === "path" || p.required)) continue;
    const fields = bodyFields(op.body);
    if (!fields || fields.length === 0) continue;
    if (fields.some((f) => f.kind === "json" && f.required)) continue; // needs nested lines
    if (/\/(import|imports|sync|run|runs|start|link|setup|test|bulk|batch)(\/|$)/.test(op.path)) continue;
    out.push({ op, fields: fields.filter((f) => f.kind !== "json") });
  }
  return out;
}

function score(fields: Field[], columns: string[]): number {
  const cols = new Set(columns.map(norm));
  return fields.reduce((n, f) => n + (cols.has(norm(f.name)) || cols.has(norm(f.label)) ? (f.required ? 3 : 1) : 0), 0);
}

function guess(field: Field, columns: string[]): Source {
  const keys = [norm(field.name), norm(field.label)];
  const index = columns.findIndex((c) => keys.includes(norm(c)) || (norm(c).length > 3 && keys.some((k) => k.includes(norm(c)) || norm(c).includes(k))));
  if (index >= 0) return { kind: "column", index };
  const d = field.schema.default;
  if (field.required && field.kind === "select" && field.options.length === 1) return { kind: "fixed", value: field.options[0] };
  if (field.required && d !== undefined && d !== null) return { kind: "fixed", value: String(d) };
  if (field.required && /currency/.test(field.name)) return { kind: "fixed", value: "USD" };
  return { kind: "none" };
}

function title(op: Operation): string {
  return op.summary ? `${op.summary}` : `${op.group}`;
}

export function RecordImport(props: { section: string; file: { id: string; filename: string }; onClose: () => void }) {
  const [table, setTable] = useState<Table | null>(null);
  const [catalog, setCatalog] = useState<Operation[] | null>(null);
  const [error, setError] = useState("");
  const [choice, setChoice] = useState("");
  const [overrides, setOverrides] = useState<Record<string, Record<string, Source>>>({});
  const [refs, setRefs] = useState<Record<string, Row[]>>({});
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    let alive = true;
    Promise.all([get<Table>(`/api/v1/files/${props.file.id}/table`), get<Catalog>("/api/v1/operations")])
      .then(([t, c]) => {
        if (!alive) return;
        setTable(t);
        setCatalog(c.operations);
      })
      .catch((e: unknown) => alive && setError(errorText(e)));
    return () => {
      alive = false;
    };
  }, [props.file.id]);

  const options = useMemo(() => {
    if (!catalog || !table) return [];
    const preferred = [props.section, ...(ALSO[props.section] ?? [])];
    return creators(catalog)
      .map((c) => ({ ...c, rank: (preferred.includes(c.op.workspace) ? 1000 : 0) + score(c.fields, table.columns) * 10 - preferred.indexOf(c.op.workspace) }))
      .filter((c) => c.rank > 0)
      .sort((a, b) => b.rank - a.rank || title(a.op).localeCompare(title(b.op)));
  }, [catalog, table, props.section]);

  const chosen = options.find((o) => o.op.id === choice) ?? options[0];
  // Each field's source: what the person chose, else a guess from the column names.
  const sources: Record<string, Source> = {};
  if (chosen && table) for (const f of chosen.fields) sources[f.name] = overrides[chosen.op.id]?.[f.name] ?? guess(f, table.columns);
  const setSource = (field: string, source: Source) =>
    chosen && setOverrides((all) => ({ ...all, [chosen.op.id]: { ...(all[chosen.op.id] ?? {}), [field]: source } }));

  // Records the rows can refer to by name (customer, account, product…).
  useEffect(() => {
    if (!chosen) return;
    const tables = [...new Set(chosen.fields.filter((f) => f.kind === "ref" && f.ref).map((f) => f.ref as string))];
    Promise.all(tables.map((t) => list(t).then((p) => [t, p.items] as const).catch(() => [t, [] as Row[]] as const))).then((pairs) => setRefs(Object.fromEntries(pairs)));
  }, [chosen?.op.id]); // eslint-disable-line react-hooks/exhaustive-deps

  function resolve(field: Field, raw: string): string {
    if (field.kind !== "ref" || !field.ref) return raw;
    const value = raw.trim().toLowerCase();
    const rows = refs[field.ref] ?? [];
    const hit = rows.find((r) => String(r.id).toLowerCase() === value) ??
      rows.find((r) => recordLabel(r).toLowerCase() === value) ??
      rows.find((r) => Object.values(r).some((v) => typeof v === "string" && v.trim().toLowerCase() === value));
    if (!hit) throw new Error(`${field.label}: no record called "${raw}"`);
    return String(hit.id);
  }

  function bodyFor(row: string[]): Record<string, unknown> {
    if (!chosen) return {};
    const body: Record<string, unknown> = {};
    for (const f of chosen.fields) {
      const source = sources[f.name] ?? { kind: "none" };
      if (source.kind === "none") continue;
      const raw = source.kind === "column" ? (row[source.index] ?? "") : source.value;
      if (raw.trim() === "") continue;
      let value = raw.trim();
      if (f.kind === "number" || (f.schema.type === "string" && f.hint.includes("decimal"))) value = value.replace(/[$,\s]/g, "");
      if (f.kind === "checkbox") value = /^(1|y|yes|true|x)$/i.test(value) ? "true" : "false";
      body[f.name] = convert(f, resolve(f, value));
    }
    return body;
  }

  async function run() {
    if (!chosen || !table) return;
    setBusy(true);
    setResult(null);
    const outcome: Result = { done: 0, failed: [] };
    for (let i = 0; i < table.rows.length; i++) {
      setProgress(i + 1);
      try {
        await request(chosen.op.method, chosen.op.path, bodyFor(table.rows[i]));
        outcome.done++;
      } catch (e) {
        outcome.failed.push({ row: i + 2, message: errorText(e) });
      }
    }
    setResult(outcome);
    setBusy(false);
    if (outcome.done) announceRecordsChanged();
  }

  if (error) return <Notice kind="error">{error}</Notice>;
  if (!table || !catalog) return <p className="rwMuted">Reading {props.file.filename}…</p>;
  if (!options.length) return <Notice kind="info">Nothing in this section can be created from a spreadsheet row. Open the file, or upload it in the section where its records belong.</Notice>;

  const missing = chosen ? chosen.fields.filter((f) => f.required && (sources[f.name]?.kind ?? "none") === "none") : [];
  let preview: { body?: Record<string, unknown>; error?: string }[] = [];
  try {
    preview = table.rows.slice(0, 3).map((r) => {
      try {
        return { body: bodyFor(r) };
      } catch (e) {
        return { error: errorText(e) };
      }
    });
  } catch {
    preview = [];
  }

  return (
    <Card title={`Import ${props.file.filename} as records`} testId="record-import">
      <p className="rwMuted small">
        {table.rows.length.toLocaleString("en-US")} row{table.rows.length === 1 ? "" : "s"} found{table.truncated ? " (only the first 5,000 are imported)" : ""}. Each row is created exactly as if it were typed in, with the same checks and permissions, and is recorded in the audit trail. Choose None for anything your file does not have.
      </p>
      <div className="rwForm">
        <label>
          <span>Each row creates</span>
          <select value={chosen?.op.id ?? ""} onChange={(e) => {
              setChoice(e.target.value);
              setResult(null);
            }} data-testid="import-kind" disabled={busy}>
            {options.map((o) => (
              <option key={o.op.id} value={o.op.id}>
                {title(o.op)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {chosen ? (
        <div className="rwTable">
          <table data-testid="import-mapping">
            <thead>
              <tr>
                <th>Field</th>
                <th>Comes from</th>
              </tr>
            </thead>
            <tbody>
              {chosen.fields.map((f) => {
                const source = sources[f.name] ?? { kind: "none" };
                const selectValue = source.kind === "column" ? `c${source.index}` : source.kind;
                return (
                  <tr key={f.name}>
                    <td>
                      {f.label}
                      {f.required ? <span className="rwMuted small"> (needed)</span> : null}
                      {f.kind === "ref" ? <div className="rwMuted small">a name or id</div> : null}
                    </td>
                    <td>
                      <select
                        value={selectValue}
                        disabled={busy}
                        aria-label={`${f.label} comes from`}
                        onChange={(e) => {
                          const v = e.target.value;
                          setSource(f.name, v === "none" ? { kind: "none" } : v === "fixed" ? { kind: "fixed", value: f.options[0] ?? "" } : { kind: "column", index: Number(v.slice(1)) });
                        }}
                      >
                        <option value="none">None</option>
                        {table.columns.map((c, i) => (
                          <option key={i} value={`c${i}`}>
                            Column: {c}
                          </option>
                        ))}
                        <option value="fixed">Same value for every row…</option>
                      </select>
                      {source.kind === "fixed" ? (
                        f.options.length ? (
                          <select value={source.value} disabled={busy} onChange={(e) => setSource(f.name, { kind: "fixed", value: e.target.value })}>
                            {f.options.map((o) => (
                              <option key={o}>{o}</option>
                            ))}
                          </select>
                        ) : (
                          <input value={source.value} disabled={busy} placeholder={f.kind === "ref" ? "name or id" : f.label} onChange={(e) => setSource(f.name, { kind: "fixed", value: e.target.value })} />
                        )
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {missing.length ? (
        <Notice kind="info">
          Set to None: {missing.map((f) => f.label).join(", ")}. If Krov WorkAgent needs them, those rows are skipped and listed after the import; use &ldquo;Same value for every row&rdquo; to fill one in.
        </Notice>
      ) : null}
      {preview.length ? (
        <details>
          <summary>Preview of the first rows</summary>
          <pre className="small">{preview.map((p, i) => `Row ${i + 2}: ${p.error ?? JSON.stringify(p.body)}`).join("\n")}</pre>
        </details>
      ) : null}
      <div className="rwActions">
        <button type="button" className="rwBtn primary" disabled={busy || !chosen} onClick={run} data-testid="import-run">
          {busy ? `Importing ${progress} of ${table.rows.length}…` : `Import ${table.rows.length.toLocaleString("en-US")} row${table.rows.length === 1 ? "" : "s"}`}
        </button>
        <button type="button" className="rwBtn" disabled={busy} onClick={props.onClose}>
          Close
        </button>
      </div>
      {result ? (
        <Notice kind={result.failed.length ? (result.done ? "info" : "error") : "ok"}>
          <span data-testid="import-result">
            Imported {result.done} of {result.done + result.failed.length}.
            {result.failed.length ? ` ${result.failed.length} skipped:` : ""}
          </span>
          {result.failed.length ? (
            <ul className="small">
              {result.failed.slice(0, 20).map((f) => (
                <li key={f.row}>
                  Row {f.row}: {f.message}
                </li>
              ))}
              {result.failed.length > 20 ? <li>…and {result.failed.length - 20} more.</li> : null}
            </ul>
          ) : null}
        </Notice>
      ) : null}
    </Card>
  );
}
