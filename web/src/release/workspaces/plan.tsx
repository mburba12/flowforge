"use client";

import { useState } from "react";

import { del, errorText, get, post, put } from "../client";
import { useLoad, usePermissions } from "../hooks";
import { ActionButton, Badge, Card, Grid, Notice, RequiresPermission, Table, Workspace, useActionLog } from "../ui";

type Line = { code: string; description: string; quantity: string; unit: string; unit_price: string; amount: string };
type Quote = { lines: Line[]; total: string; currency: string };
type Invoice = {
  id: string;
  number: string;
  period_start: string;
  period_end: string;
  total: string;
  status: string;
  charge_on: string;
  emailed_to: string | null;
  emailed_at: string | null;
  last_error: string | null;
  lines: Line[];
} & Record<string, unknown>;
type PlanInfo = { code: string; name: string; price: string; description: string; users: number; storage_gb: number; archive_gb: number; ai_questions: number };
type Custom = {
  base_users: number;
  base_price: string;
  per_user: string;
  min_users: number;
  max_users: number;
  base_storage_gb: number;
  storage_gb_per_user: number;
  base_archive_gb: number;
  archive_gb_per_user: number;
  base_ai_questions: number;
  ai_questions_per_user: number;
};

/** The Custom plan for a company of `people` (the server's formula, for the calculator). */
export function customPlan(c: Custom, people: number): PlanInfo {
  const users = Math.max(c.min_users, Math.min(c.max_users, Math.round(people) || c.min_users));
  const extra = users - c.base_users;
  return {
    code: "custom",
    name: "Custom",
    price: (Number(c.base_price) + Number(c.per_user) * extra).toFixed(2),
    description: `Sized for ${users.toLocaleString("en-US")} people.`,
    users,
    storage_gb: c.base_storage_gb + c.storage_gb_per_user * extra,
    archive_gb: c.base_archive_gb + c.archive_gb_per_user * extra,
    ai_questions: c.base_ai_questions + c.ai_questions_per_user * extra,
  };
}

type Summary = {
  exempt: boolean;
  plan: PlanInfo;
  plans: PlanInfo[];
  custom: Custom;
  used: { people: number; storage_gb: string; ai_questions: number; requests: number };
  card: { brand: string; last4: string; exp_month: number; exp_year: number } | null;
  month: { start: string; end: string; today: string };
  estimate: Quote;
  invoices: Invoice[];
  payments_ready: boolean;
  email_ready: boolean;
  charge_after_business_days: number;
};

const usd = (value: string | number) => Number(value).toLocaleString("en-US", { style: "currency", currency: "USD" });
const whole = (value: string | number) => Number(value).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const longDate = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" });
const num = (value: string | number) => Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 });
const storage = (gb: number) => (gb >= 1000 ? `${num(gb / 1000)} TB` : `${gb} GB`);

export function PlanWorkspace() {
  return (
    <Workspace title="Billing & plan" description="One monthly price per workspace. Every plan includes every feature; plans differ in how many people, how much storage and how many Krov AI questions they include." accent="#8b7cff">
      <RequiresPermission permission="account.billing.read" area="Billing & plan">
        <PlanContent />
      </RequiresPermission>
    </Workspace>
  );
}

function PlanContent() {
  const [version, setVersion] = useState(0);
  const summary = useLoad(() => get<Summary>("/api/v1/account-billing/summary"), `billing:${version}`);
  const refresh = () => setVersion((v) => v + 1);
  const s = summary.data;
  if (summary.error) return <Notice kind="error">{summary.error}</Notice>;
  if (!s) return <p className="rwMuted">Loading…</p>;
  const included: { what: string; used: string; plan: string }[] = [
    { what: "People", used: num(s.used.people), plan: `up to ${num(s.plan.users)}` },
    { what: "Storage", used: `${num(s.used.storage_gb)} GB`, plan: storage(s.plan.storage_gb) },
    { what: "Krov AI questions this month", used: num(s.used.ai_questions), plan: num(s.plan.ai_questions) },
  ];
  const partial = s.estimate.lines.some((l) => Number(l.quantity) < 1);
  return (
    <>
      {s.exempt ? <Notice kind="info">This is your own business workspace: it is never billed and has no limits. The figures below show what a customer on this plan would pay.</Notice> : null}
      <Grid>
        <Card title={`Your plan: ${s.plan.name}`} testId="billing-estimate">
          <p data-testid="billing-plan-price" className="rwBig">
            {whole(s.plan.price)} <span className="rwMuted small">per month</span>
          </p>
          <p className="rwMuted small">{s.plan.description}</p>
          <Table
            testId="billing-included"
            rows={included}
            columns={[
              { key: "what", label: "Included" },
              { key: "used", label: "Used", align: "right" },
              { key: "plan", label: "Your plan", align: "right" },
            ]}
          />
          <p className="rwMuted small" data-testid="billing-this-month">
            This month ({longDate(s.month.start)} – {longDate(s.month.end)}): <b>{usd(s.estimate.total)}</b>
            {partial ? " (charged from the day your account opened)" : ""}. Your invoice is emailed on the 1st of next month and the card on file is charged automatically{" "}
            {s.charge_after_business_days} business days later.
          </p>
        </Card>
        <CardOnFile summary={s} onChange={refresh} />
      </Grid>
      <ChoosePlan summary={s} onChange={refresh} />
      <Invoices invoices={s.invoices} onChange={refresh} />
    </>
  );
}

function CardOnFile({ summary, onChange }: { summary: Summary; onChange: () => void }) {
  const { can, loaded } = usePermissions();
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [log, onDone] = useActionLog();
  const card = summary.card;
  const manage = loaded && can("account.billing.manage");

  async function startCardSetup() {
    setBusy(true);
    setError("");
    try {
      const { url } = await post<{ url: string }>("/api/v1/account-billing/card", { authorize_automatic_charges: agree });
      window.location.assign(url); // Stripe's secure page; the card number never touches Krov WorkAgent
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <Card title="Card on file" testId="billing-card">
      {card ? (
        <p data-testid="card-on-file">
          <b>{card.brand.charAt(0).toUpperCase() + card.brand.slice(1)}</b> ending in <b>{card.last4}</b>, expires {String(card.exp_month).padStart(2, "0")}/{card.exp_year}
        </p>
      ) : (
        <p className="rwMuted">No card on file yet. Add one so invoices are paid automatically.</p>
      )}
      {!summary.payments_ready ? <Notice kind="info">Card payments are not switched on for this server yet (the Stripe key is missing).</Notice> : null}
      {manage ? (
        <>
          <label className="rwCheck">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} data-testid="billing-authorize" />
            <span>
              I authorize Krov WorkAgent to charge this card automatically for each monthly invoice, {summary.charge_after_business_days} business days after the invoice is emailed.
            </span>
          </label>
          <div className="rwActions">
            <button type="button" className="rwBtn primary" disabled={!agree || busy || !summary.payments_ready} onClick={startCardSetup} data-testid="billing-add-card">
              {busy ? "Opening secure card page…" : card ? "Replace card" : "Add a card"}
            </button>
            {card ? (
              <ActionButton
                label="Remove card"
                permission="account.billing.manage"
                testId="billing-remove-card"
                onDone={(m, ok) => {
                  onDone(m, ok);
                  onChange();
                }}
                run={() => del("/api/v1/account-billing/card")}
              />
            ) : null}
          </div>
          {error ? <Notice kind="error">{error}</Notice> : null}
          {log}
        </>
      ) : (
        <p className="rwMuted small">Only the workspace owner can change the card.</p>
      )}
    </Card>
  );
}

function ChoosePlan({ summary, onChange }: { summary: Summary; onChange: () => void }) {
  const { can, loaded } = usePermissions();
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const manage = loaded && can("account.billing.manage");

  const [people, setPeople] = useState(String(summary.plan.code === "custom" ? summary.plan.users : summary.custom.min_users));
  const custom = customPlan(summary.custom, Number(people));

  async function choose(plan: PlanInfo) {
    setBusy(plan.code);
    setMessage(null);
    try {
      await put("/api/v1/account-billing/plan", plan.code === "custom" ? { plan: "custom", users: plan.users } : { plan: plan.code });
      setMessage({ ok: true, text: `You're now on the ${plan.name} plan. Your next invoice charges ${whole(plan.price)} a month.` });
      onChange();
    } catch (e) {
      setMessage({ ok: false, text: errorText(e) });
    } finally {
      setBusy("");
    }
  }

  return (
    <Card title="Plans" testId="billing-plans">
      <p className="rwMuted small">Every plan includes every feature. Moving your data in and syncing banks, payroll and carriers are free. Change plans any time; the invoice on the 1st charges the plan you are on then.</p>
      <Table<PlanInfo>
        testId="billing-plan-table"
        rows={summary.plans}
        columns={[
          { key: "name", label: "Plan", render: (p) => (p.code === summary.plan.code ? <b>{p.name} (yours)</b> : p.name) },
          { key: "price", label: "Per month", align: "right", render: (p) => whole(p.price) },
          { key: "users", label: "People", align: "right", render: (p) => `up to ${num(p.users)}` },
          { key: "storage_gb", label: "Storage", align: "right", render: (p) => storage(p.storage_gb) },
          { key: "archive_gb", label: "Archive", align: "right", render: (p) => storage(p.archive_gb) },
          { key: "ai_questions", label: "Krov AI questions / month", align: "right", render: (p) => num(p.ai_questions) },
          {
            key: "code",
            label: "",
            render: (p) =>
              p.code === summary.plan.code ? (
                <Badge value="current" />
              ) : manage ? (
                <button type="button" className="rwBtn" disabled={!!busy} onClick={() => choose(p)} data-testid={`plan-choose-${p.code}`}>
                  {busy === p.code ? "Switching…" : `Switch to ${p.name}`}
                </button>
              ) : null,
          },
        ]}
      />
      {!manage && loaded ? <p className="rwMuted small">Only the workspace owner can change the plan.</p> : null}
      {message ? <Notice kind={message.ok ? "ok" : "error"}>{message.text}</Notice> : null}
      <div className="rwForm" data-testid="custom-plan">
        <h3>Custom: for companies with more than {summary.custom.base_users} people</h3>
        <p className="rwMuted small">
          Enterprise&apos;s {whole(summary.custom.base_price)} for {summary.custom.base_users} people, plus {whole(summary.custom.per_user)} a month for each person beyond that, with storage and Krov AI questions growing to match.
        </p>
        <div className="rwInlineForm">
          <label>
            <span>People in your company</span>
            <input type="number" min={summary.custom.min_users} max={summary.custom.max_users} step="1" value={people} onChange={(e) => setPeople(e.target.value)} data-testid="custom-people" />
          </label>
          <p className="rwBig" data-testid="custom-price">
            {whole(custom.price)} <span className="rwMuted small">per month</span>
          </p>
        </div>
        <p className="rwMuted small">
          Includes up to {num(custom.users)} people, {storage(custom.storage_gb)} storage, {storage(custom.archive_gb)} archive and {num(custom.ai_questions)} Krov AI questions a month.
        </p>
        {manage ? (
          <button
            type="button"
            className="rwBtn primary"
            disabled={!!busy || (summary.plan.code === "custom" && summary.plan.users === custom.users)}
            onClick={() => choose(custom)}
            data-testid="plan-choose-custom"
          >
            {busy === "custom" ? "Switching…" : summary.plan.code === "custom" ? `Change to ${num(custom.users)} people` : "Switch to Custom"}
          </button>
        ) : null}
      </div>
    </Card>
  );
}

function Invoices({ invoices, onChange }: { invoices: Invoice[]; onChange: () => void }) {
  const [log, onDone] = useActionLog();
  return (
    <Card title="Invoices" testId="billing-invoices">
      <Table<Invoice>
        rows={invoices}
        empty="No invoices yet. Your first one arrives on the 1st of next month."
        columns={[
          { key: "number", label: "Invoice" },
          { key: "period_start", label: "Month", render: (i) => new Date(`${i.period_start}T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" }) },
          { key: "total", label: "Total", align: "right", render: (i) => usd(i.total) },
          { key: "status", label: "Status", render: (i) => <Badge value={i.status === "open" ? "scheduled" : i.status} /> },
          { key: "charge_on", label: "Card charged on", render: (i) => (i.status === "paid" ? "Paid" : longDate(i.charge_on)) },
          { key: "emailed_to", label: "Emailed to", render: (i) => i.emailed_to || "—" },
          {
            key: "id",
            label: "",
            render: (i) =>
              i.status === "failed" || i.status === "uncollected" ? (
                <ActionButton
                  label="Pay now"
                  permission="account.billing.manage"
                  onDone={(m, ok) => {
                    onDone(m, ok);
                    onChange();
                  }}
                  run={() => post(`/api/v1/account-billing/invoices/${i.id}/pay`)}
                />
              ) : i.last_error ? (
                <span className="rwMuted small">{i.last_error}</span>
              ) : null,
          },
        ]}
      />
      {log}
    </Card>
  );
}
