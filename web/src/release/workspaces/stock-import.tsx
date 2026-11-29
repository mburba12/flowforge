"use client";

import { useEffect, useRef, useState } from "react";

import { errorText, fileText, get, post, type Row } from "../client";
import { usePermissions } from "../hooks";
import type { useGl } from "../refs";
import { Card, Notice } from "../ui";

/**
 * Import stock counts from CSV files (from the computer, or already in the Inventory files).
 * Columns are matched by name: sku, quantity, warehouse, and optionally location, unit_cost,
 * name, price. Nothing changes until the preview is confirmed.
 */

type Line = {
  source: string;
  sku: string;
  quantity: number;
  warehouse: string;
  location: string;
  unitCost: number | null;
  name: string;
  price: number | null;
};
type Problem = { source: string; text: string };
type Mode = "set" | "add";
type Ctx = { ready: boolean; missing: string[]; values: Record<string, string> };

const ALIASES: Record<string, string[]> = {
  sku: ["sku", "item", "item_code", "product", "product_sku", "part", "part_number"],
  quantity: ["quantity", "qty", "count", "counted", "counted_qty", "on_hand", "onhand"],
  warehouse: ["warehouse", "warehouse_code", "site", "store"],
  location: ["location", "location_code", "bin", "shelf"],
  unitCost: ["unit_cost", "cost", "standard_cost"],
  name: ["name", "product_name", "description", "item_name"],
  price: ["price", "sales_price", "unit_price"],
};

/** Minimal CSV reader: quotes, escaped quotes, commas/semicolons/tabs, CRLF. */
export function parseCsv(text: string): string[][] {
  const clean = text.replace(/^﻿/, "");
  const first = clean.split(/\r?\n/, 1)[0] ?? "";
  const sep = [",", ";", "\t"].reduce((best, s) => (first.split(s).length > first.split(best).length ? s : best), ",");
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < clean.length; i++) {
    const ch = clean[i];
    if (quoted) {
      if (ch === '"' && clean[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === sep) {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && clean[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += ch;
  }
  if (cell || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c.trim()));
}

function toNumber(value: string | undefined): number | null {
  if (value === undefined) return null;
  const v = value.replace(/[$,\s]/g, "");
  if (!v) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : NaN;
}

export function readLines(source: string, text: string): { lines: Line[]; problems: Problem[] } {
  const rows = parseCsv(text);
  const problems: Problem[] = [];
  if (!rows.length) return { lines: [], problems: [{ source, text: "The file is empty." }] };
  const header = rows[0].map((h) => h.trim().toLowerCase().replace(/[\s-]+/g, "_"));
  const col = (field: string) => header.findIndex((h) => ALIASES[field].includes(h));
  const idx = Object.fromEntries(Object.keys(ALIASES).map((k) => [k, col(k)])) as Record<string, number>;
  const missing = ["sku", "quantity"].filter((k) => idx[k] < 0);
  if (missing.length) {
    return { lines: [], problems: [{ source, text: `No ${missing.join(" or ")} column. Expected a header like: sku,quantity,warehouse` }] };
  }
  const lines: Line[] = [];
  rows.slice(1).forEach((r, i) => {
    const at = (k: string) => (idx[k] >= 0 ? (r[idx[k]] ?? "").trim() : "");
    const where = `${source} row ${i + 2}`;
    const sku = at("sku");
    const quantity = toNumber(at("quantity"));
    const unitCost = toNumber(at("unitCost"));
    const price = toNumber(at("price"));
    if (!sku) return problems.push({ source: where, text: "No SKU." });
    if (quantity === null || Number.isNaN(quantity)) return problems.push({ source: where, text: `Quantity "${at("quantity")}" is not a number.` });
    if (Number.isNaN(unitCost) || (unitCost ?? 0) < 0) return problems.push({ source: where, text: `Unit cost "${at("unitCost")}" is not valid.` });
    lines.push({ source: where, sku, quantity, warehouse: at("warehouse"), location: at("location"), unitCost, name: at("name"), price: Number.isNaN(price) ? null : price });
  });
  return { lines, problems };
}

/** Every row of a resource (the list endpoint pages at 200). */
async function allRows(resource: string): Promise<Row[]> {
  const out: Row[] = [];
  for (let offset = 0; offset < 100_000; offset += 200) {
    const page = await get<{ total: number; items: Row[] }>(`/api/v1/business/${resource}`, { limit: 200, offset });
    out.push(...page.items);
    if (page.items.length < 200 || out.length >= page.total) break;
  }
  return out;
}

type Catalog = { products: Row[]; warehouses: Row[]; locations: Row[] };

const norm = (s: unknown) => String(s ?? "").trim().toUpperCase();
const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(4).replace(/0+$/, ""));

export function StockImport(props: {
  /** A file handed over from Inventory → Files ("Import"). */
  preset?: File | null;
  gl: ReturnType<typeof useGl>;
  ctx: Ctx;
  onDone: () => void;
}) {
  const { can, loaded } = usePermissions();
  const input = useRef<HTMLInputElement>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [mode, setMode] = useState<Mode>("set");
  const [ledger, setLedger] = useState(true);
  const [createMissing, setCreateMissing] = useState(true);
  const [invAccount, setInvAccount] = useState("");
  const [cogsAccount, setCogsAccount] = useState("");
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [catalog, setCatalog] = useState<Catalog>({ products: [], warehouses: [], locations: [] });
  const allowed = loaded && can("inventory.write");
  const canSetup = loaded && can("inventory.setup");

  const { products, warehouses } = catalog;
  const productBySku = new Map(products.map((p) => [norm(p.sku), p]));
  const warehouseByCode = new Map(warehouses.map((w) => [norm(w.code), w]));
  const defaultWarehouse = warehouses.length === 1 ? warehouses[0] : null;
  const whCode = (l: Line) => norm(l.warehouse) || norm(defaultWarehouse?.code);

  const unknownSkus = [...new Set(lines.filter((l) => !productBySku.has(norm(l.sku))).map((l) => norm(l.sku)))];
  const unknownWarehouses = [...new Set(lines.map(whCode).filter((c) => c && !warehouseByCode.has(c)))];
  const noWarehouse = lines.filter((l) => !whCode(l));

  async function load(sources: { name: string; text: () => Promise<string> }[]) {
    setResult(null);
    setBusy("Reading…");
    try {
      const [p, w, l] = await Promise.all([allRows("products"), allRows("warehouses"), allRows("locations")]);
      setCatalog({ products: p, warehouses: w, locations: l });
    } catch (e) {
      setBusy("");
      setResult({ ok: false, text: errorText(e) });
      return;
    }
    const all: Line[] = [];
    const bad: Problem[] = [];
    for (const s of sources) {
      try {
        const r = readLines(s.name, await s.text());
        all.push(...r.lines);
        bad.push(...r.problems);
      } catch (e) {
        bad.push({ source: s.name, text: errorText(e) });
      }
    }
    setLines(all);
    setProblems(bad);
    setBusy("");
  }

  const presetFile = props.preset;
  useEffect(() => {
    if (!presetFile) return;
    // Deferred so the preview loads after this render (load updates state).
    const timer = setTimeout(() => void load([{ name: presetFile.name, text: () => presetFile.text() }]), 0);
    return () => clearTimeout(timer);
  }, [presetFile]);

  async function loadFromFiles() {
    try {
      const files = await get<{ id: string; filename: string }[]>("/api/v1/files", { section: "inventory" });
      const csvs = files.filter((f) => /\.(csv|txt)$/i.test(f.filename));
      if (!csvs.length) {
        setResult({ ok: false, text: "No CSV files in Inventory → Files yet." });
        return;
      }
      await load(csvs.map((f) => ({ name: f.filename, text: () => fileText(`/api/v1/files/${f.id}/content`) })));
    } catch (e) {
      setResult({ ok: false, text: errorText(e) });
    }
  }

  async function apply() {
    setResult(null);
    // Without a posting context the stock is still imported, just not valued in the ledger.
    const postValue = ledger && props.ctx.ready;
    if (noWarehouse.length) {
      setResult({ ok: false, text: `${noWarehouse.length} row(s) have no warehouse, and the workspace doesn't have exactly one to default to.` });
      return;
    }
    if ((unknownSkus.length || unknownWarehouses.length) && !createMissing) {
      setResult({ ok: false, text: "Some SKUs or warehouses don't exist yet. Tick “Create the missing ones” or remove those rows." });
      return;
    }
    // "None" for the new products' accounts: pick the likeliest ones.
    const pick = (type: string, words: RegExp) => {
      const options = props.gl.accountOptions(type);
      return (options.find((o) => words.test(o.label)) ?? options[0])?.value ?? "";
    };
    const inventoryAccount = invAccount || pick("asset", /inventor|stock/i);
    const costAccount = cogsAccount || pick("expense", /cost of (goods|sales)|cogs/i);
    if (unknownSkus.length && (!inventoryAccount || !costAccount)) {
      setResult({ ok: false, text: "Set up an asset and an expense account (Accounting) so new products can be created." });
      return;
    }
    setBusy("Importing…");
    const failures: string[] = [];
    try {
      // 0. Re-read the catalog so a retry never creates a product or warehouse twice.
      const [cp, cw, cl] = await Promise.all([allRows("products"), allRows("warehouses"), allRows("locations")]);
      setCatalog({ products: cp, warehouses: cw, locations: cl });
      const whs = new Map(cw.map((w) => [norm(w.code), w]));
      const prods = new Map(cp.map((p) => [norm(p.sku), p]));
      // 1. Warehouses and products that don't exist yet.
      for (const code of [...new Set(lines.map(whCode).filter((c) => c && !whs.has(c)))]) {
        const w = await post<{ id: string; code: string }>("/api/v3b/warehouses", { code, name: code });
        whs.set(code, { id: w.id, code });
      }
      for (const sku of [...new Set(lines.map((l) => norm(l.sku)).filter((k) => !prods.has(k)))]) {
        const first = lines.find((l) => norm(l.sku) === sku);
        const original = first?.sku.trim() ?? sku;
        const cost = first?.unitCost ?? 0;
        const p = await post<{ id: string; sku: string }>("/api/v3b/products", {
          sku: original,
          name: first?.name || original,
          base_uom: "EA",
          sales_price: String(first?.price ?? 0),
          standard_cost: String(cost),
          inventory_account_id: inventoryAccount,
          cogs_account_id: costAccount,
        });
        prods.set(sku, { id: p.id, sku: original, standard_cost: cost });
      }
      // 2. A location for each row: the named one, else the warehouse's first, else a new STOCK bin.
      const locs = [...cl];
      const locationFor = async (warehouseId: string, code: string): Promise<string> => {
        const own = locs.filter((l) => l.warehouse_id === warehouseId);
        const hit = code ? own.find((l) => norm(l.code) === norm(code)) : own[0];
        if (hit) return String(hit.id);
        const made = await post<{ id: string }>("/api/v3b/locations", { warehouse_id: warehouseId, code: code || "STOCK" });
        locs.push({ id: made.id, warehouse_id: warehouseId, code: code || "STOCK" });
        return made.id;
      };
      // 3. Combine rows per product + location (counts: the last one wins; additions: summed).
      const targets = new Map<string, { line: Line; productId: string; warehouseId: string; locationId: string; qty: number; cost: number }>();
      for (const l of lines) {
        const p = prods.get(norm(l.sku));
        const w = whs.get(whCode(l));
        if (!p || !w) continue;
        const locationId = await locationFor(String(w.id), l.location);
        const key = `${p.id}|${locationId}`;
        const prev = targets.get(key);
        const cost = l.unitCost ?? Number(p.standard_cost ?? 0);
        targets.set(key, { line: l, productId: String(p.id), warehouseId: String(w.id), locationId, qty: mode === "add" && prev ? prev.qty + l.quantity : l.quantity, cost });
      }
      // 4. Current stock, read fresh so a count sets exactly the counted quantity.
      const fresh = await allRows("inventory");
      const onHand = new Map(fresh.map((b) => [`${b.product_id}|${b.location_id}`, Number(b.on_hand ?? 0)]));
      const run = crypto.randomUUID().slice(0, 8);
      let changed = 0;
      let unchanged = 0;
      let i = 0;
      for (const [key, t] of targets) {
        i++;
        const delta = mode === "set" ? t.qty - (onHand.get(key) ?? 0) : t.qty;
        if (Math.abs(delta) < 1e-9) {
          unchanged++;
          continue;
        }
        try {
          await post("/api/v3b/inventory/adjust", {
            product_id: t.productId,
            warehouse_id: t.warehouseId,
            location_id: t.locationId,
            quantity: fmt(delta),
            unit_cost: String(t.cost),
            idempotency_key: `csv-${run}-${i}`,
            accounting: postValue
              ? {
                  ledger_id: props.ctx.values.ledger_id,
                  period_id: props.ctx.values.period_id,
                  offset_account_id: props.ctx.values.offset_account_id,
                  adjustment_date: new Date().toISOString().slice(0, 10),
                }
              : undefined,
          });
          changed++;
        } catch (e) {
          failures.push(`${t.line.source} (${t.line.sku}): ${errorText(e)}`);
        }
      }
      const made = [
        unknownSkus.length ? `${unknownSkus.length} product${unknownSkus.length === 1 ? "" : "s"}` : "",
        unknownWarehouses.length ? `${unknownWarehouses.length} warehouse${unknownWarehouses.length === 1 ? "" : "s"}` : "",
      ].filter(Boolean);
      const summary =
        `Imported: ${changed} stock line${changed === 1 ? "" : "s"} adjusted` +
        (unchanged ? `, ${unchanged} already matched` : "") +
        (made.length ? `; created ${made.join(" and ")}` : "") +
        ".";
      setResult(failures.length ? { ok: false, text: `${summary} ${failures.length} failed: ${failures.join(" · ")}` } : { ok: true, text: summary });
      if (!failures.length) {
        setLines([]);
        setProblems([]);
      }
      props.onDone();
    } catch (e) {
      setResult({ ok: false, text: `${errorText(e)}${failures.length ? ` · ${failures.join(" · ")}` : ""}` });
      props.onDone();
    } finally {
      setBusy("");
    }
  }

  return (
    <Card title="Import stock counts (CSV)" testId="stock-import">
      <p className="rwMuted">
        Columns: <code>sku</code>, <code>quantity</code>, <code>warehouse</code> — optional <code>location</code>, <code>unit_cost</code>, <code>name</code>, <code>price</code>. You
        see a preview before anything changes.
      </p>
      {!allowed && loaded ? <p className="rwMuted">Requires permission inventory.write.</p> : null}
      <div className="rowActions">
        <input
          ref={input}
          type="file"
          accept=".csv,.txt"
          multiple
          hidden
          data-testid="stock-import-input"
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            if (input.current) input.current.value = "";
            void load(files.map((f) => ({ name: f.name, text: () => f.text() })));
          }}
        />
        <button type="button" className="rwBtn primary" disabled={!allowed || !!busy} onClick={() => input.current?.click()}>
          Choose CSV files
        </button>
        <button type="button" className="rwBtn" disabled={!allowed || !!busy} onClick={() => void loadFromFiles()} data-testid="stock-import-from-files">
          Use CSVs in Inventory files
        </button>
      </div>
      {busy ? <p className="rwMuted">{busy}</p> : null}
      {problems.length ? (
        <Notice kind="error">
          {problems.length} row{problems.length === 1 ? "" : "s"} skipped: {problems.slice(0, 8).map((p) => `${p.source}: ${p.text}`).join(" · ")}
          {problems.length > 8 ? ` · and ${problems.length - 8} more` : ""}
        </Notice>
      ) : null}
      {lines.length ? (
        <div className="rwStack" data-testid="stock-import-preview">
          <div className="rwTable">
            <table>
              <thead>
                <tr>
                  <th>SKU</th>
                  <th>Warehouse</th>
                  <th>Location</th>
                  <th className="r">{mode === "set" ? "Counted" : "Add"}</th>
                  <th>From</th>
                </tr>
              </thead>
              <tbody>
                {lines.slice(0, 200).map((l, i) => (
                  <tr key={i}>
                    <td>
                      {l.sku}
                      {productBySku.has(norm(l.sku)) ? null : <span className="pill"> new</span>}
                    </td>
                    <td>
                      {whCode(l) || "—"}
                      {whCode(l) && !warehouseByCode.has(whCode(l)) ? <span className="pill"> new</span> : null}
                    </td>
                    <td>{l.location || "default"}</td>
                    <td className="r">{fmt(l.quantity)}</td>
                    <td className="rwMuted small">{l.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {lines.length > 200 ? <p className="rwMuted">…and {lines.length - 200} more rows.</p> : null}
          </div>
          <div className="rwFields">
            <label>
              <span>The quantities are</span>
              <select aria-label="The quantities are" value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
                <option value="set">Counted stock — set on hand to this number</option>
                <option value="add">Additions — add to what is on hand</option>
              </select>
            </label>
            <label className="rwCheck">
              <input type="checkbox" checked={ledger} onChange={(e) => setLedger(e.target.checked)} />
              <span>Post value to the ledger (uses the posting context above; skipped if none is chosen)</span>
            </label>
            {unknownSkus.length || unknownWarehouses.length ? (
              <label className="rwCheck">
                <input type="checkbox" checked={createMissing} disabled={!canSetup} onChange={(e) => setCreateMissing(e.target.checked)} />
                <span>
                  Create the missing ones ({[unknownSkus.length ? `${unknownSkus.length} product${unknownSkus.length === 1 ? "" : "s"}` : "", unknownWarehouses.length ? `${unknownWarehouses.length} warehouse${unknownWarehouses.length === 1 ? "" : "s"}` : ""].filter(Boolean).join(", ")})
                  {canSetup ? "" : " — needs permission inventory.setup"}
                </span>
              </label>
            ) : null}
            {unknownSkus.length && createMissing ? (
              <>
                <label>
                  <span>Inventory account for new products</span>
                  <select aria-label="Inventory account for new products" value={invAccount} onChange={(e) => setInvAccount(e.target.value)}>
                    <option value="">None — choose for me</option>
                    {props.gl.accountOptions("asset").map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>Cost-of-goods account for new products</span>
                  <select aria-label="Cost-of-goods account for new products" value={cogsAccount} onChange={(e) => setCogsAccount(e.target.value)}>
                    <option value="">None — choose for me</option>
                    {props.gl.accountOptions("expense").map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            ) : null}
          </div>
          <div className="rowActions">
            <button type="button" className="rwBtn primary" disabled={!allowed || !!busy} onClick={() => void apply()} data-testid="stock-import-apply">
              Import {lines.length} row{lines.length === 1 ? "" : "s"}
            </button>
            <button
              type="button"
              className="rwBtn"
              disabled={!!busy}
              onClick={() => {
                setLines([]);
                setProblems([]);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {result ? <Notice kind={result.ok ? "ok" : "error"}>{result.text}</Notice> : null}
    </Card>
  );
}
