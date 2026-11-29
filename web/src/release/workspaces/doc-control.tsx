"use client";

import { type ReactNode, useState } from "react";

import { del, errorText, get, openFile, post, put, upload } from "../client";
import { useLoad, usePermissions } from "../hooks";
import { Badge, Card, Details, Notice, Table, Tabs, Workspace } from "../ui";

/**
 * Document control: controlled documents (numbered by type), revisions with redlines and
 * files, signed review and approval, change orders, read-and-understood training,
 * periodic review, links and retirement. Every decision opens the electronic signature
 * dialog (the API answers 428 until the person signs).
 */

const API = "/api/v1/doc-control";
const READ = "doccontrol.read";
const WRITE = "doccontrol.write";
const APPROVE = "doccontrol.approve";
const SETUP = "doccontrol.setup";

type DocType = { id: string; code: string; name: string; prefix: string; review_months: number; training_required: boolean; retention_years: number; is_active: boolean };
type Doc = {
  id: string;
  number: string;
  title: string;
  type_id: string;
  type_code: string;
  type_name: string;
  category: string | null;
  description: string | null;
  origin: string;
  external_source: string | null;
  owner: string;
  owner_id: string;
  status: string;
  effective_version: string | null;
  effective_revision_id: string | null;
  latest_version: string | null;
  latest_status: string | null;
  latest_revision_id: string | null;
  review_months: number;
  next_review_date: string | null;
  review_overdue: boolean;
  obsolete_reason: string | null;
  retain_until: string | null;
};
type Rev = {
  id: string;
  document_id: string;
  version: string;
  status: string;
  title: string;
  change_summary: string | null;
  change_reason: string | null;
  change_order_id: string | null;
  created_by: string;
  created_at: string | null;
  approved_at: string | null;
  effective_date: string | null;
  effective_at: string | null;
  content_hash: string;
  content?: string;
  imported?: boolean;
  legacy_approved_by?: string | null;
  legacy_approved_on?: string | null;
  legacy_reference?: string | null;
};
type Task = {
  id: string;
  kind: string;
  status: string;
  round: number;
  assignee_id: string;
  assignee: string;
  due_date: string | null;
  overdue: boolean;
  decided_at: string | null;
  comment: string | null;
  signature_id: string | null;
  content_hash: string | null;
  revision_id: string | null;
  change_order_id: string | null;
  document_id: string | null;
  subject: string;
};
type Training = { id: string; document_id: string; revision_id: string; number: string; title: string; version: string; person: string; user_id: string; status: string; due_date: string | null; overdue: boolean; acknowledged_at: string | null };
type Signature = { id: string; printed_name: string; meaning: string; signed_at: string | null; reason: string | null; signature_hash: string };
type CommentRow = { id: string; author: string; body: string; resolved: boolean; created_at: string | null };
type Redline = { against: string | null; added: number; removed: number; changed: boolean; lines: { op: string; text: string }[]; fields: { field: string; before: string; after: string }[] };
type FileRow = { id: string; filename: string; content_type: string; size_bytes: number; note: string | null };
type Activity = { at: string | null; who: string; action: string; record_type: string; details: Record<string, unknown> };
type People = { people: { id: string; name: string; email: string }[]; roles: { id: string; name: string }[]; me: string };
type Overview = {
  documents: Record<string, number>;
  reviews_due: number;
  open_change_orders: number;
  training: Record<string, number>;
  my_tasks: Task[];
  my_training: Training[];
};
type Order = { id: string; number: string; title: string; reason: string; impact: string | null; priority: string; status: string; created_by: string; created_at: string | null; items: number };

const STATUS: Record<string, string> = {
  draft: "Draft",
  in_review: "In review",
  approved: "Approved",
  effective: "Effective",
  superseded: "Superseded",
  obsolete: "Obsolete",
  withdrawn: "Withdrawn",
  implemented: "Implemented",
  cancelled: "Cancelled",
  pending: "Pending",
  waiting: "Waiting",
  rejected: "Changes requested",
  acknowledged: "Read and understood",
};

function label(status: string | null | undefined): string {
  return status ? (STATUS[status] ?? status) : "";
}

function day(value: string | null | undefined): string {
  if (!value) return "";
  return new Date(value.length === 10 ? `${value}T12:00:00` : value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

function stamp(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "";
}

function StatusBadge({ status }: { status: string | null | undefined }) {
  return <Badge value={label(status)} />;
}

/** Shared busy/message handling for buttons. */
function useRunner(onDone: () => void) {
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  async function run(key: string, action: () => Promise<string>) {
    setBusy(key);
    setMessage(null);
    try {
      setMessage({ ok: true, text: await action() });
      onDone();
    } catch (error) {
      setMessage({ ok: false, text: errorText(error) });
    } finally {
      setBusy("");
    }
  }
  const notice = message ? <Notice kind={message.ok ? "ok" : "error"}>{message.text}</Notice> : null;
  return { busy, run, notice };
}

function Btn(props: { label: string; onClick: () => void; busy?: boolean; disabled?: boolean; primary?: boolean; testId?: string; title?: string }) {
  return (
    <button type="button" className={props.primary ? "rwBtn primary" : "rwBtn"} onClick={props.onClick} disabled={props.busy || props.disabled} data-testid={props.testId} title={props.title}>
      {props.busy ? "Working…" : props.label}
    </button>
  );
}

function Field(props: { label: string; children: ReactNode }) {
  return (
    <label className="dcField">
      <span>{props.label}</span>
      {props.children}
    </label>
  );
}

// ------------------------------------------------------------------ workspace
export function DocControlWorkspace() {
  const { can, loaded } = usePermissions();
  const [tab, setTab] = useState("inbox");
  const [openDoc, setOpenDoc] = useState("");
  const [openRev, setOpenRev] = useState("");
  const [openOrder, setOpenOrder] = useState("");
  const [tick, setTick] = useState(0);
  const refresh = () => setTick((t) => t + 1);
  const overview = useLoad(() => get<Overview>(`${API}/overview`), `dc-overview:${tick}`);
  const people = useLoad(() => get<People>(`${API}/people`), "dc-people");
  const types = useLoad(() => get<DocType[]>(`${API}/types`), `dc-types:${tick}`);

  if (loaded && !can(READ)) {
    return (
      <Workspace title="Document control" description="Controlled documents, revisions, approvals, change orders and training." accent="#0f766e">
        <Notice kind="info">Document control needs the permission {READ}. Ask an owner or manager to grant it to your role.</Notice>
      </Workspace>
    );
  }

  const o = overview.data;
  const ctx: Ctx = { people: people.data, types: types.data ?? [], refresh, openDoc: (id) => { setOpenRev(""); setOpenDoc(id); setTab("documents"); }, openRev: (id) => { setOpenRev(id); }, openOrder: (id) => { setOpenOrder(id); setTab("orders"); }, tick };
  return (
    <Workspace
      title="Document control"
      description="Controlled documents with numbered revisions, signed review and approval, change orders, read-and-understood training and periodic review. Every decision is electronically signed and recorded in the audit trail."
      accent="#0f766e"
    >
      <div className="rwKpis" data-testid="dc-kpis">
        <article>
          <span>Effective documents</span>
          <strong>{o?.documents.effective ?? 0}</strong>
        </article>
        <article>
          <span>In draft or review</span>
          <strong>{(o?.documents.draft ?? 0) + (o?.documents.in_review ?? 0)}</strong>
        </article>
        <article>
          <span>Waiting on me</span>
          <strong className={o?.my_tasks.length ? "warnText" : ""}>{(o?.my_tasks.length ?? 0) + (o?.my_training.length ?? 0)}</strong>
        </article>
        <article>
          <span>Periodic reviews due (30 days)</span>
          <strong className={o?.reviews_due ? "warnText" : ""}>{o?.reviews_due ?? 0}</strong>
        </article>
        <article>
          <span>Training overdue</span>
          <strong className={o?.training.overdue ? "warnText" : ""}>{o?.training.overdue ?? 0}</strong>
        </article>
      </div>
      {overview.error ? <Notice kind="error">{overview.error}</Notice> : null}
      <Tabs
        tabs={[
          { id: "inbox", label: "My work" },
          { id: "documents", label: "Documents" },
          { id: "orders", label: "Change orders" },
          { id: "training", label: "Training" },
          { id: "setup", label: "Document types" },
          { id: "import", label: "Import existing QMS" },
        ]}
        active={tab}
        onChange={(id) => {
          setTab(id);
          if (id !== "documents") setOpenDoc("");
        }}
      />
      {tab === "inbox" ? <Inbox ctx={ctx} overview={o} /> : null}
      {tab === "documents" ? (
        openRev ? (
          <RevisionPanel ctx={ctx} revisionId={openRev} onBack={() => setOpenRev("")} />
        ) : openDoc ? (
          <DocumentPanel ctx={ctx} documentId={openDoc} onBack={() => setOpenDoc("")} />
        ) : (
          <DocumentsTab ctx={ctx} />
        )
      ) : null}
      {tab === "orders" ? (
        openRev ? (
          <RevisionPanel ctx={ctx} revisionId={openRev} onBack={() => setOpenRev("")} />
        ) : openOrder ? (
          <OrderPanel ctx={ctx} orderId={openOrder} onBack={() => setOpenOrder("")} />
        ) : (
          <OrdersTab ctx={ctx} />
        )
      ) : null}
      {tab === "training" ? <TrainingTab ctx={ctx} /> : null}
      {tab === "setup" ? <SetupTab ctx={ctx} canSetup={can(SETUP)} /> : null}
      {tab === "import" ? <ImportTab ctx={ctx} canSetup={can(SETUP)} canApprove={can(APPROVE)} /> : null}
    </Workspace>
  );
}

type Ctx = {
  people: People | null;
  types: DocType[];
  refresh: () => void;
  openDoc: (id: string) => void;
  openRev: (id: string) => void;
  openOrder: (id: string) => void;
  tick: number;
};

// ------------------------------------------------------------------ my work
function Inbox({ ctx, overview }: { ctx: Ctx; overview: Overview | null }) {
  const runner = useRunner(ctx.refresh);
  return (
    <>
      {runner.notice}
      <Card title="Reviews and approvals waiting on me" testId="dc-my-tasks">
        <Table<Task>
          rows={overview?.my_tasks ?? null}
          empty="Nothing waiting on you."
          columns={[
            { key: "subject", label: "Document or change order" },
            { key: "kind", label: "Asked to", render: (t) => (t.kind === "approval" ? "Approve (signed)" : "Review") },
            { key: "due_date", label: "Due", render: (t) => <span className={t.overdue ? "warnText" : ""}>{day(t.due_date)}</span> },
            {
              key: "open",
              label: "",
              render: (t) => <Btn label="Open" testId={`dc-open-task-${t.id}`} onClick={() => (t.revision_id ? (ctx.openDoc(t.document_id ?? ""), ctx.openRev(t.revision_id)) : ctx.openOrder(t.change_order_id ?? ""))} />,
            },
          ]}
        />
      </Card>
      <Card title="Documents I need to read" testId="dc-my-training">
        <Table<Training>
          rows={overview?.my_training ?? null}
          empty="No training waiting on you."
          columns={[
            { key: "number", label: "Number" },
            { key: "title", label: "Title" },
            { key: "version", label: "Version" },
            { key: "due_date", label: "Due", render: (t) => <span className={t.overdue ? "warnText" : ""}>{day(t.due_date)}</span> },
            {
              key: "act",
              label: "",
              render: (t) => (
                <div className="rwActions">
                  <Btn label="Read" onClick={() => (ctx.openDoc(t.document_id), ctx.openRev(t.revision_id))} />
                  <Btn
                    label="I have read and understood"
                    primary
                    testId={`dc-ack-${t.id}`}
                    busy={runner.busy === t.id}
                    onClick={() => runner.run(t.id, async () => (await post(`${API}/training/${t.id}/acknowledge`), `Recorded: you read and understood ${t.number} version ${t.version}.`))}
                  />
                </div>
              ),
            },
          ]}
        />
      </Card>
    </>
  );
}

// ------------------------------------------------------------------ documents
function DocumentsTab({ ctx }: { ctx: Ctx }) {
  const { can } = usePermissions();
  const [q, setQ] = useState("");
  const [typeId, setTypeId] = useState("");
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [reviewDue, setReviewDue] = useState(false);
  const [creating, setCreating] = useState(false);
  const list = useLoad(
    () => get<{ total: number; items: Doc[]; categories: string[] }>(`${API}/documents`, { q: q || undefined, type_id: typeId || undefined, status: status || undefined, category: category || undefined, review_due: reviewDue || undefined }),
    `dc-docs:${q}:${typeId}:${status}:${category}:${reviewDue}:${ctx.tick}`,
  );
  return (
    <>
      {creating ? <NewDocument ctx={ctx} onClose={() => setCreating(false)} /> : null}
      <Card
        title={`Controlled documents${list.data ? ` (${list.data.total})` : ""}`}
        testId="dc-documents"
        aside={can(WRITE) && !creating ? <Btn label="New document" primary testId="dc-new-document" onClick={() => setCreating(true)} /> : null}
      >
        <div className="rwFilters dcFilters">
          <input type="search" placeholder="Search number, title or text" aria-label="Search documents" value={q} onChange={(e) => setQ(e.target.value)} />
          <select aria-label="Type" value={typeId} onChange={(e) => setTypeId(e.target.value)}>
            <option value="">All types</option>
            {ctx.types.map((t) => (
              <option key={t.id} value={t.id}>
                {t.code} · {t.name}
              </option>
            ))}
          </select>
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any status</option>
            {["draft", "in_review", "effective", "obsolete"].map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
          <select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {(list.data?.categories ?? []).map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
          <label className="rwInline">
            <input type="checkbox" checked={reviewDue} onChange={(e) => setReviewDue(e.target.checked)} /> Periodic review due
          </label>
        </div>
        <Table<Doc>
          rows={list.data?.items ?? null}
          loading={list.loading}
          error={list.error}
          empty="No documents match."
          onSelect={(d) => ctx.openDoc(d.id)}
          columns={[
            { key: "number", label: "Number" },
            { key: "title", label: "Title" },
            { key: "type_name", label: "Type" },
            { key: "status", label: "Status", render: (d) => <StatusBadge status={d.status} /> },
            { key: "effective_version", label: "Effective", render: (d) => d.effective_version ?? "—" },
            { key: "latest", label: "Working version", render: (d) => (d.latest_version && d.latest_version !== d.effective_version ? `${d.latest_version} · ${label(d.latest_status)}` : "") },
            { key: "owner", label: "Owner" },
            { key: "next_review_date", label: "Next review", render: (d) => <span className={d.review_overdue ? "warnText" : ""}>{day(d.next_review_date)}</span> },
          ]}
        />
      </Card>
    </>
  );
}

function NewDocument({ ctx, onClose }: { ctx: Ctx; onClose: () => void }) {
  const active = ctx.types.filter((t) => t.is_active);
  const [typeId, setTypeId] = useState(active[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("");
  const [owner, setOwner] = useState("");
  const [source, setSource] = useState("");
  const [content, setContent] = useState("");
  const runner = useRunner(ctx.refresh);
  const type = ctx.types.find((t) => t.id === typeId);
  const external = type?.code === "EXT";
  return (
    <Card title="New controlled document" testId="dc-new-form" aside={<Btn label="Close" onClick={onClose} />}>
      <div className="dcGrid">
        <Field label="Type">
          <select value={typeId} onChange={(e) => setTypeId(e.target.value)} data-testid="dc-new-type">
            {active.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} ({t.prefix}-…)
              </option>
            ))}
          </select>
        </Field>
        <Field label="Title">
          <input value={title} onChange={(e) => setTitle(e.target.value)} data-testid="dc-new-title" />
        </Field>
        <Field label="Category (optional)">
          <input value={category} onChange={(e) => setCategory(e.target.value)} placeholder="e.g. Reprocessing" />
        </Field>
        <Field label="Owner">
          <select value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">Me</option>
            {(ctx.people?.people ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        {external ? (
          <Field label="Source (publisher, standard, supplier, edition)">
            <input value={source} onChange={(e) => setSource(e.target.value)} />
          </Field>
        ) : null}
      </div>
      <Field label="Text of the first draft (version 1.0); files can be attached next">
        <textarea className="dcText" rows={8} value={content} onChange={(e) => setContent(e.target.value)} data-testid="dc-new-content" />
      </Field>
      <div className="rwActions">
        <Btn
          label="Create draft"
          primary
          testId="dc-create"
          busy={runner.busy === "create"}
          disabled={!title.trim() || !typeId}
          onClick={() =>
            runner.run("create", async () => {
              const doc = await post<Doc>(`${API}/documents`, {
                type_id: typeId,
                title,
                category: category || null,
                owner_id: owner || null,
                origin: external ? "external" : "internal",
                external_source: source || null,
                content,
              });
              onClose();
              ctx.openDoc(doc.id);
              return `Created ${doc.number}.`;
            })
          }
        />
      </div>
      {runner.notice}
    </Card>
  );
}

type DocDetail = {
  document: Doc;
  revisions: Rev[];
  links: { id: string; direction: string; relation: string; document_id: string | null; label: string; note: string | null }[];
  training_requirements: { id: string; who: string; kind: string; due_days: number }[];
  training: Training[];
  periodic_reviews: { id: string; reviewed_by: string; outcome: string; note: string | null; next_review_date: string | null; at: string | null }[];
  activity: Activity[];
};

function DocumentPanel({ ctx, documentId, onBack }: { ctx: Ctx; documentId: string; onBack: () => void }) {
  const { can } = usePermissions();
  const [tick, setTick] = useState(0);
  const detail = useLoad(() => get<DocDetail>(`${API}/documents/${documentId}`), `dc-doc:${documentId}:${tick}:${ctx.tick}`);
  const runner = useRunner(() => {
    setTick((t) => t + 1);
    ctx.refresh();
  });
  const [form, setForm] = useState("");
  const [text1, setText1] = useState("");
  const [choice, setChoice] = useState("");
  if (detail.error) return <Notice kind="error">{detail.error}</Notice>;
  const d = detail.data;
  if (!d) return <p className="rwMuted">Loading…</p>;
  const doc = d.document;
  const open = d.revisions.find((r) => ["draft", "in_review", "approved"].includes(r.status));
  const closeForm = () => {
    setForm("");
    setText1("");
    setChoice("");
  };
  return (
    <>
      <div className="rwActions">
        <Btn label="← All documents" onClick={onBack} />
        <Btn label="Export complete record" testId="dc-export" onClick={() => void openFile(`${API}/documents/${doc.id}/export`, `${doc.number}-record.json`, false)} />
      </div>
      {runner.notice}
      {doc.status === "obsolete" ? <Notice kind="error">OBSOLETE — not for use. {doc.obsolete_reason} Kept until {day(doc.retain_until)}.</Notice> : null}
      <Card title={`${doc.number} · ${doc.title}`} testId="dc-document" aside={<StatusBadge status={doc.status} />}>
        <Details
          items={[
            ["Type", doc.type_name],
            ["Effective version", doc.effective_version ?? "None yet"],
            ["Owner", doc.owner],
            ["Category", doc.category ?? ""],
            ["Origin", doc.origin === "external" ? `External: ${doc.external_source ?? ""}` : "Internal"],
            ["Periodic review", `Every ${doc.review_months} months${doc.next_review_date ? `, next ${day(doc.next_review_date)}` : ""}`],
          ]}
        />
        <div className="rwActions">
          {can(WRITE) && !open && doc.status !== "obsolete" ? <Btn label="Start a new revision" testId="dc-new-revision" onClick={() => setForm("revise")} /> : null}
          {can(WRITE) && doc.status === "effective" ? <Btn label="Record periodic review" testId="dc-periodic" onClick={() => setForm("periodic")} /> : null}
          {can(APPROVE) && doc.status !== "obsolete" ? <Btn label="Make obsolete…" testId="dc-obsolete" onClick={() => setForm("obsolete")} /> : null}
        </div>
        {form === "revise" ? (
          <div className="dcInlineForm">
            <Field label="Kind of change">
              <select value={choice} onChange={(e) => setChoice(e.target.value)}>
                <option value="minor">Minor (e.g. 1.0 → 1.1)</option>
                <option value="major">Major (e.g. 1.0 → 2.0)</option>
              </select>
            </Field>
            <Field label="Why is it changing? (required)">
              <input value={text1} onChange={(e) => setText1(e.target.value)} data-testid="dc-revision-reason" />
            </Field>
            <div className="rwActions">
              <Btn
                label="Start draft"
                primary
                testId="dc-start-revision"
                disabled={!text1.trim()}
                busy={runner.busy === "revise"}
                onClick={() =>
                  runner.run("revise", async () => {
                    const rev = await post<Rev>(`${API}/documents/${doc.id}/revisions`, { level: choice || "minor", change_reason: text1 });
                    closeForm();
                    ctx.openRev(rev.id);
                    return `Started version ${rev.version}.`;
                  })
                }
              />
              <Btn label="Cancel" onClick={closeForm} />
            </div>
          </div>
        ) : null}
        {form === "periodic" ? (
          <div className="dcInlineForm">
            <Field label="Outcome">
              <select value={choice} onChange={(e) => setChoice(e.target.value)}>
                <option value="no_change">Still correct — no change needed</option>
                <option value="revise">Needs revising — start a draft</option>
              </select>
            </Field>
            <Field label="Notes">
              <input value={text1} onChange={(e) => setText1(e.target.value)} />
            </Field>
            <div className="rwActions">
              <Btn
                label="Record review"
                primary
                busy={runner.busy === "periodic"}
                onClick={() =>
                  runner.run("periodic", async () => {
                    const r = await post<{ next_review_date: string }>(`${API}/documents/${doc.id}/periodic-review`, { outcome: choice || "no_change", note: text1 || null });
                    closeForm();
                    return `Review recorded. Next review ${day(r.next_review_date)}.`;
                  })
                }
              />
              <Btn label="Cancel" onClick={closeForm} />
            </div>
          </div>
        ) : null}
        {form === "obsolete" ? (
          <div className="dcInlineForm">
            <Field label="Reason (required; you will be asked to sign)">
              <input value={text1} onChange={(e) => setText1(e.target.value)} data-testid="dc-obsolete-reason" />
            </Field>
            <div className="rwActions">
              <Btn
                label="Sign and make obsolete"
                primary
                disabled={!text1.trim()}
                busy={runner.busy === "obsolete"}
                onClick={() =>
                  runner.run("obsolete", async () => {
                    await post(`${API}/documents/${doc.id}/obsolete`, { reason: text1 });
                    closeForm();
                    return `${doc.number} is obsolete.`;
                  })
                }
              />
              <Btn label="Cancel" onClick={closeForm} />
            </div>
          </div>
        ) : null}
      </Card>

      <Card title="Revision history" testId="dc-revisions">
        <Table<Rev>
          rows={d.revisions}
          onSelect={(r) => ctx.openRev(r.id)}
          columns={[
            { key: "version", label: "Version" },
            { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
            { key: "change_reason", label: "Reason for change" },
            { key: "change_summary", label: "What changed" },
            { key: "created_by", label: "Author / approval", render: (r) => (r.imported ? `Imported · approved in previous system${r.legacy_approved_by ? ` by ${r.legacy_approved_by}` : ""}${r.legacy_approved_on ? ` on ${day(r.legacy_approved_on)}` : ""}${r.legacy_reference ? ` (${r.legacy_reference})` : ""}` : r.created_by) },
            { key: "effective_date", label: "Effective", render: (r) => day(r.effective_date) },
          ]}
        />
      </Card>

      <div className="rwGrid">
        <Card title="Training (read and understood)" testId="dc-training-req">
          <ul className="dcList">
            {d.training_requirements.map((r) => (
              <li key={r.id}>
                {r.kind === "role" ? `Everyone in role ${r.who}` : r.who} · within {r.due_days} days
                {can(WRITE) ? (
                  <button type="button" className="rwBtn dcSmall" onClick={() => runner.run(r.id, async () => (await del(`/api/v1/doc-control/training-requirements/${r.id}`), "Training requirement removed."))}>
                    Remove
                  </button>
                ) : null}
              </li>
            ))}
            {d.training_requirements.length === 0 ? <li className="rwMuted">Nobody is required to read this document yet.</li> : null}
          </ul>
          {can(WRITE) ? (
            <div className="rwActions">
              <select aria-label="Person or role to train" value={form === "train" ? choice : ""} onChange={(e) => (setForm("train"), setChoice(e.target.value))} data-testid="dc-train-who">
                <option value="">Require training for…</option>
                <optgroup label="Roles">
                  {(ctx.people?.roles ?? []).map((r) => (
                    <option key={r.id} value={`role:${r.id}`}>
                      {r.name}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="People">
                  {(ctx.people?.people ?? []).map((p) => (
                    <option key={p.id} value={`user:${p.id}`}>
                      {p.name}
                    </option>
                  ))}
                </optgroup>
              </select>
              <Btn
                label="Add"
                testId="dc-train-add"
                disabled={form !== "train" || !choice}
                onClick={() =>
                  runner.run("train", async () => {
                    const [kind, id] = choice.split(":");
                    const r = await post<{ assigned: number }>(`${API}/documents/${doc.id}/training`, kind === "role" ? { role_id: id } : { user_id: id });
                    closeForm();
                    return `Training required${r.assigned ? `; assigned to ${r.assigned} people now` : ""}.`;
                  })
                }
              />
            </div>
          ) : null}
          <Table<Training>
            rows={d.training}
            empty="No training records yet (assigned when a version becomes effective)."
            columns={[
              { key: "person", label: "Person" },
              { key: "version", label: "Version" },
              { key: "status", label: "Status", render: (t) => <StatusBadge status={t.status} /> },
              { key: "due_date", label: "Due", render: (t) => <span className={t.overdue ? "warnText" : ""}>{day(t.due_date)}</span> },
              { key: "acknowledged_at", label: "Signed", render: (t) => stamp(t.acknowledged_at) },
            ]}
          />
        </Card>

        <Card title="Links" testId="dc-links">
          <ul className="dcList">
            {d.links.map((l) => (
              <li key={l.id}>
                <span className="rwMuted">{l.direction === "in" ? `${l.relation} by` : l.relation}</span>{" "}
                {l.document_id ? (
                  <button type="button" className="dcLink" onClick={() => ctx.openDoc(l.document_id ?? "")}>
                    {l.label}
                  </button>
                ) : (
                  l.label
                )}
                {l.direction === "out" && can(WRITE) ? (
                  <button type="button" className="rwBtn dcSmall" onClick={() => runner.run(l.id, async () => (await del(`${API}/links/${l.id}`), "Link removed."))}>
                    Remove
                  </button>
                ) : null}
              </li>
            ))}
            {d.links.length === 0 ? <li className="rwMuted">No links.</li> : null}
          </ul>
          {can(WRITE) ? <AddLink documentId={doc.id} run={runner.run} /> : null}
        </Card>
      </div>

      <Card title="Periodic reviews">
        <Table
          rows={d.periodic_reviews}
          empty="No periodic reviews recorded yet."
          columns={[
            { key: "at", label: "When", render: (r) => day(r.at as string) },
            { key: "reviewed_by", label: "By" },
            { key: "outcome", label: "Outcome", render: (r) => (r.outcome === "revise" ? "Needs revising" : "No change") },
            { key: "note", label: "Notes" },
            { key: "next_review_date", label: "Next review", render: (r) => day(r.next_review_date as string) },
          ]}
        />
      </Card>
      <ActivityCard rows={d.activity} />
    </>
  );
}

function AddLink({ documentId, run }: { documentId: string; run: (key: string, action: () => Promise<string>) => Promise<void> }) {
  const [target, setTarget] = useState("");
  const [relation, setRelation] = useState("references");
  const [recordType, setRecordType] = useState("");
  const [ref, setRef] = useState("");
  const docs = useLoad(() => get<{ items: Doc[] }>(`${API}/documents`, { limit: 500 }), "dc-link-docs");
  return (
    <div className="dcInlineForm">
      <div className="dcGrid">
        <Field label="Relation">
          <select value={relation} onChange={(e) => setRelation(e.target.value)}>
            {["references", "related", "implements", "parent", "child"].map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </Field>
        <Field label="Document">
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Another record (below)</option>
            {(docs.data?.items ?? [])
              .filter((d) => d.id !== documentId)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.number} {d.title}
                </option>
              ))}
          </select>
        </Field>
        {!target ? (
          <>
            <Field label="Record type">
              <input value={recordType} onChange={(e) => setRecordType(e.target.value)} placeholder="product, CAPA, complaint…" />
            </Field>
            <Field label="Reference">
              <input value={ref} onChange={(e) => setRef(e.target.value)} placeholder="e.g. RET-2201 Retractor" />
            </Field>
          </>
        ) : null}
      </div>
      <Btn
        label="Add link"
        disabled={!target && !(recordType.trim() && ref.trim())}
        onClick={() =>
          run("link", async () => {
            await post(`${API}/documents/${documentId}/links`, target ? { relation, target_document_id: target } : { relation, target_type: recordType, target_ref: ref });
            setTarget("");
            setRef("");
            setRecordType("");
            return "Linked.";
          })
        }
      />
    </div>
  );
}

function ActivityCard({ rows }: { rows: Activity[] }) {
  return (
    <Card title="Audit trail" testId="dc-activity">
      <Table<Activity & Record<string, unknown>>
        rows={rows as (Activity & Record<string, unknown>)[]}
        empty="No activity yet."
        columns={[
          { key: "at", label: "When", render: (a) => stamp(a.at) },
          { key: "who", label: "Who" },
          { key: "action", label: "What", render: (a) => a.action.replace(/_/g, " ") },
          { key: "record_type", label: "Record", render: (a) => a.record_type.replace(/^dc_/, "").replace(/_/g, " ") },
          { key: "details", label: "Details", render: (a) => <code className="dcCode">{summarize(a.details)}</code> },
        ]}
      />
    </Card>
  );
}

function summarize(details: Record<string, unknown> | null): string {
  if (!details) return "";
  return Object.entries(details)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ")
    .slice(0, 300);
}

// ------------------------------------------------------------------ revision
type RevDetail = {
  revision: Rev & { content: string };
  document: { id: string; number: string; status: string };
  change_order: { id: string; number: string; status: string } | null;
  files: FileRow[];
  tasks: Task[];
  comments: CommentRow[];
  signatures: Signature[];
  redline: Redline;
};

function RevisionPanel({ ctx, revisionId, onBack }: { ctx: Ctx; revisionId: string; onBack: () => void }) {
  const { can } = usePermissions();
  const [tick, setTick] = useState(0);
  const detail = useLoad(() => get<RevDetail>(`${API}/revisions/${revisionId}`), `dc-rev:${revisionId}:${tick}:${ctx.tick}`);
  const runner = useRunner(() => {
    setTick((t) => t + 1);
    ctx.refresh();
  });
  const [edit, setEdit] = useState<{ title: string; content: string; summary: string; reason: string; effective: string } | null>(null);
  const [comment, setComment] = useState("");
  const [decision, setDecision] = useState("");
  const [showRedline, setShowRedline] = useState(true);
  if (detail.error) return <Notice kind="error">{detail.error}</Notice>;
  const d = detail.data;
  if (!d) return <p className="rwMuted">Loading…</p>;
  const r = d.revision;
  const draft = r.status === "draft";
  const me = ctx.people?.me ?? "";
  const mine = d.tasks.find((t) => t.assignee_id === me && t.status === "pending");
  const notCurrent = ["superseded", "obsolete", "withdrawn"].includes(r.status);
  return (
    <>
      <div className="rwActions">
        <Btn label={`← ${d.document.number}`} onClick={onBack} />
        {d.change_order ? <Btn label={`Change order ${d.change_order.number}`} onClick={() => ctx.openOrder(d.change_order?.id ?? "")} /> : null}
      </div>
      {runner.notice}
      {notCurrent ? <Notice kind="error">{label(r.status).toUpperCase()} — not the current version; do not use.</Notice> : null}
      <Card title={`${d.document.number} version ${r.version} · ${r.title}`} testId="dc-revision" aside={<StatusBadge status={r.status} />}>
        <Details
          items={[
            ["Reason for change", r.change_reason ?? ""],
            ["What changed", r.change_summary ?? ""],
            ["Author", r.created_by],
            ["Planned effective date", r.effective_date ? day(r.effective_date) : "When approved"],
            ["Effective since", stamp(r.effective_at)],
            ["Content fingerprint (SHA-256)", <code key="h" className="dcCode">{r.content_hash.slice(0, 16)}…</code>],
          ]}
        />
        {mine ? (
          <div className="dcDecision" data-testid="dc-decision">
            <strong>{mine.kind === "approval" ? "Your approval is needed" : "Your review is needed"}</strong>
            <textarea rows={2} placeholder={mine.kind === "approval" ? "Comment (optional when approving, required when asking for changes)" : "Comment"} value={decision} onChange={(e) => setDecision(e.target.value)} aria-label="Decision comment" />
            <div className="rwActions">
              <Btn
                label={mine.kind === "approval" ? "Approve and sign" : "Accept and sign"}
                primary
                testId="dc-approve"
                busy={runner.busy === "approve"}
                onClick={() =>
                  runner.run("approve", async () => {
                    const res = await post<{ outcome: string }>(`${API}/tasks/${mine.id}/approve`, { comment: decision || null });
                    setDecision("");
                    return res.outcome === "approved" ? "Signed. All approvals are in: the version is approved." : "Signed and recorded.";
                  })
                }
              />
              <Btn
                label="Ask for changes"
                testId="dc-reject"
                disabled={!decision.trim()}
                busy={runner.busy === "reject"}
                onClick={() =>
                  runner.run("reject", async () => {
                    await post(`${API}/tasks/${mine.id}/reject`, { comment: decision });
                    setDecision("");
                    return "Signed. The draft went back to its author.";
                  })
                }
              />
            </div>
          </div>
        ) : null}
        <div className="rwActions">
          {draft && can(WRITE) && !edit ? <Btn label="Edit draft" testId="dc-edit" onClick={() => setEdit({ title: r.title, content: r.content, summary: r.change_summary ?? "", reason: r.change_reason ?? "", effective: r.effective_date ?? "" })} /> : null}
          {r.status === "in_review" && can(WRITE) && !r.change_order_id ? <Btn label="Withdraw from review" onClick={() => runner.run("withdraw", async () => (await post(`${API}/revisions/${r.id}/withdraw`), "Back to draft."))} /> : null}
          {draft && can(WRITE) && !r.change_order_id ? <Btn label="Discard draft" onClick={() => runner.run("discard", async () => (await post(`${API}/revisions/${r.id}/withdraw`), "Draft discarded (kept in the history as withdrawn)."))} /> : null}
          {r.status === "approved" && can(APPROVE) ? <Btn label="Release now (sign)" primary testId="dc-release" onClick={() => runner.run("release", async () => (await post(`${API}/revisions/${r.id}/release`), `Version ${r.version} is effective.`))} /> : null}
        </div>
      </Card>

      {edit ? (
        <Card title="Edit draft" testId="dc-edit-form">
          <div className="dcGrid">
            <Field label="Title">
              <input value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} />
            </Field>
            <Field label="Reason for change">
              <input value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} />
            </Field>
            <Field label="What changed (summary)">
              <input value={edit.summary} onChange={(e) => setEdit({ ...edit, summary: e.target.value })} data-testid="dc-edit-summary" />
            </Field>
            <Field label="Planned effective date (optional)">
              <input type="date" value={edit.effective} onChange={(e) => setEdit({ ...edit, effective: e.target.value })} />
            </Field>
          </div>
          <Field label="Text">
            <textarea className="dcText" rows={14} value={edit.content} onChange={(e) => setEdit({ ...edit, content: e.target.value })} data-testid="dc-edit-content" />
          </Field>
          <div className="rwActions">
            <Btn
              label="Save draft"
              primary
              testId="dc-save"
              busy={runner.busy === "save"}
              onClick={() =>
                runner.run("save", async () => {
                  await put(`${API}/revisions/${r.id}`, {
                    title: edit.title,
                    content: edit.content,
                    change_summary: edit.summary,
                    change_reason: edit.reason,
                    effective_date: edit.effective || null,
                    clear_effective_date: !edit.effective,
                  });
                  setEdit(null);
                  return "Draft saved.";
                })
              }
            />
            <Btn label="Cancel" onClick={() => setEdit(null)} />
          </div>
        </Card>
      ) : null}

      {draft && can(WRITE) && !r.change_order_id && !edit ? <RouteForm ctx={ctx} path={`${API}/revisions/${r.id}/submit`} run={runner.run} /> : null}

      <div className="rwGrid">
        <Card title="Files" testId="dc-files">
          <ul className="dcList">
            {d.files.map((f) => (
              <li key={f.id}>
                <button type="button" className="dcLink" onClick={() => void openFile(`/api/v1/files/${f.id}/content`, f.filename, f.content_type === "application/pdf" || f.content_type.startsWith("image/"))}>
                  {f.filename}
                </button>{" "}
                <span className="rwMuted">{Math.max(1, Math.round(f.size_bytes / 1024))} KB</span>
                {draft && can(WRITE) ? (
                  <button type="button" className="rwBtn dcSmall" onClick={() => runner.run(f.id, async () => (await del(`${API}/revisions/${r.id}/files/${f.id}`), "File removed."))}>
                    Remove
                  </button>
                ) : null}
              </li>
            ))}
            {d.files.length === 0 ? <li className="rwMuted">No files.</li> : null}
          </ul>
          {draft && can(WRITE) ? (
            <input
              type="file"
              aria-label="Attach a file"
              data-testid="dc-file"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file) return;
                const form = new FormData();
                form.append("file", file);
                void runner.run("upload", async () => (await upload(`${API}/revisions/${r.id}/files`, form), `Attached ${file.name}.`));
              }}
            />
          ) : null}
        </Card>
        <Card title="Reviews, approvals and signatures" testId="dc-tasks">
          <Table<Task>
            rows={d.tasks}
            empty="Not routed yet."
            columns={[
              { key: "round", label: "Round" },
              { key: "kind", label: "Step", render: (t) => (t.kind === "approval" ? "Approval" : "Review") },
              { key: "assignee", label: "Person" },
              { key: "status", label: "Status", render: (t) => <StatusBadge status={t.status} /> },
              { key: "due_date", label: "Due", render: (t) => <span className={t.overdue ? "warnText" : ""}>{day(t.due_date)}</span> },
              { key: "comment", label: "Comment" },
            ]}
          />
          {d.signatures.length ? (
            <ul className="dcList dcSignatures" data-testid="dc-signatures">
              {d.signatures.map((s) => (
                <li key={s.id}>
                  <strong>{s.printed_name}</strong> · {s.meaning} · {stamp(s.signed_at)}
                  <code className="dcCode" title={s.signature_hash}>
                    {" "}
                    {s.signature_hash.slice(0, 12)}…
                  </code>
                </li>
              ))}
            </ul>
          ) : null}
        </Card>
      </div>

      <Card
        title={d.redline.against ? `What changed since version ${d.redline.against} (+${d.redline.added} / −${d.redline.removed} lines)` : "Text"}
        testId="dc-redline"
        aside={d.redline.against ? <Btn label={showRedline ? "Show clean text" : "Show changes"} onClick={() => setShowRedline(!showRedline)} /> : null}
      >
        {d.redline.fields.map((f) => (
          <p key={f.field}>
            {f.field}: <del className="dcDel">{f.before}</del> <ins className="dcIns">{f.after}</ins>
          </p>
        ))}
        <pre className="dcRedline">
          {showRedline && d.redline.against
            ? d.redline.lines.map((l, i) => (
                <div key={i} className={l.op === "insert" ? "dcIns" : l.op === "delete" ? "dcDel" : ""}>
                  {l.op === "insert" ? "+ " : l.op === "delete" ? "− " : "  "}
                  {l.text}
                </div>
              ))
            : r.content || "(no text; see the attached files)"}
        </pre>
      </Card>

      <Card title="Comments" testId="dc-comments">
        <ul className="dcList">
          {d.comments.map((c) => (
            <li key={c.id} className={c.resolved ? "rwMuted" : ""}>
              <strong>{c.author}</strong> {stamp(c.created_at)}: {c.body} {c.resolved ? "(resolved)" : null}
              {!c.resolved && can(WRITE) ? (
                <button type="button" className="rwBtn dcSmall" onClick={() => runner.run(c.id, async () => (await post(`${API}/comments/${c.id}/resolve`), "Comment resolved."))}>
                  Resolve
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        <div className="rwActions">
          <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment" aria-label="Comment" data-testid="dc-comment" />
          <Btn label="Comment" disabled={!comment.trim()} onClick={() => runner.run("comment", async () => (await post(`${API}/revisions/${r.id}/comments`, { body: comment }), setComment(""), "Comment added."))} />
        </div>
      </Card>
    </>
  );
}

function RouteForm({ ctx, path, run }: { ctx: Ctx; path: string; run: (key: string, action: () => Promise<string>) => Promise<void> }) {
  const [reviewers, setReviewers] = useState<string[]>([]);
  const [approvers, setApprovers] = useState<string[]>([]);
  const [due, setDue] = useState("");
  const people = ctx.people?.people ?? [];
  const toggle = (list: string[], id: string) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  return (
    <Card title="Send for review and approval" testId="dc-route">
      <p className="rwMuted">Reviewers decide first; approvers are asked once every review is done. Each decision is electronically signed.</p>
      <div className="dcGrid">
        <fieldset className="dcPeople">
          <legend>Reviewers (optional)</legend>
          {people.map((p) => (
            <label key={p.id} className="rwInline">
              <input type="checkbox" checked={reviewers.includes(p.id)} onChange={() => setReviewers(toggle(reviewers, p.id))} data-testid={`dc-reviewer-${p.email}`} /> {p.name}
            </label>
          ))}
        </fieldset>
        <fieldset className="dcPeople">
          <legend>Approvers (at least one)</legend>
          {people.map((p) => (
            <label key={p.id} className="rwInline">
              <input type="checkbox" checked={approvers.includes(p.id)} onChange={() => setApprovers(toggle(approvers, p.id))} data-testid={`dc-approver-${p.email}`} /> {p.name}
            </label>
          ))}
        </fieldset>
        <Field label="Due date (optional)">
          <input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </Field>
      </div>
      <Btn label="Send for review" primary testId="dc-submit" disabled={approvers.length === 0} onClick={() => run("submit", async () => (await post(path, { reviewers, approvers, due_date: due || null }), "Sent for review and approval."))} />
    </Card>
  );
}

// ------------------------------------------------------------------ change orders
type OrderDetail = {
  change_order: Order & { submitted_at: string | null; decided_at: string | null; implemented_at: string | null };
  revisions: (Rev & { document_number: string; added: number; removed: number })[];
  tasks: Task[];
  comments: CommentRow[];
  signatures: Signature[];
  activity: Activity[];
};

function OrdersTab({ ctx }: { ctx: Ctx }) {
  const { can } = usePermissions();
  const [status, setStatus] = useState("");
  const list = useLoad(() => get<Order[]>(`${API}/change-orders`, { status: status || undefined }), `dc-orders:${status}:${ctx.tick}`);
  const [title, setTitle] = useState("");
  const [reason, setReason] = useState("");
  const [impact, setImpact] = useState("");
  const [priority, setPriority] = useState("normal");
  const runner = useRunner(ctx.refresh);
  return (
    <>
      {can(WRITE) ? (
        <Card title="Open a change order" testId="dc-new-order">
          <div className="dcGrid">
            <Field label="Title">
              <input value={title} onChange={(e) => setTitle(e.target.value)} data-testid="dc-order-title" />
            </Field>
            <Field label="Priority">
              <select value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="low">Low</option>
                <option value="normal">Normal</option>
                <option value="high">High</option>
              </select>
            </Field>
          </div>
          <Field label="Reason for the change">
            <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="dc-order-reason" />
          </Field>
          <Field label="Impact (products, processes, training, validation)">
            <textarea rows={2} value={impact} onChange={(e) => setImpact(e.target.value)} />
          </Field>
          <Btn
            label="Open change order"
            primary
            testId="dc-order-create"
            disabled={!title.trim() || !reason.trim()}
            onClick={() =>
              runner.run("create", async () => {
                const o = await post<Order>(`${API}/change-orders`, { title, reason, impact: impact || null, priority });
                setTitle("");
                setReason("");
                setImpact("");
                ctx.openOrder(o.id);
                return `Opened ${o.number}.`;
              })
            }
          />
          {runner.notice}
        </Card>
      ) : null}
      <Card
        title="Change orders"
        testId="dc-orders"
        aside={
          <select aria-label="Change order status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any status</option>
            {["draft", "in_review", "approved", "implemented", "cancelled"].map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        }
      >
        <Table<Order>
          rows={list.data}
          loading={list.loading}
          error={list.error}
          empty="No change orders."
          onSelect={(o) => ctx.openOrder(o.id)}
          columns={[
            { key: "number", label: "Number" },
            { key: "title", label: "Title" },
            { key: "priority", label: "Priority" },
            { key: "items", label: "Revisions", align: "right" },
            { key: "status", label: "Status", render: (o) => <StatusBadge status={o.status} /> },
            { key: "created_by", label: "Opened by" },
            { key: "created_at", label: "Opened", render: (o) => day(o.created_at) },
          ]}
        />
      </Card>
    </>
  );
}

function OrderPanel({ ctx, orderId, onBack }: { ctx: Ctx; orderId: string; onBack: () => void }) {
  const { can } = usePermissions();
  const [tick, setTick] = useState(0);
  const detail = useLoad(() => get<OrderDetail>(`${API}/change-orders/${orderId}`), `dc-order:${orderId}:${tick}:${ctx.tick}`);
  const drafts = useLoad(() => get<{ items: Doc[] }>(`${API}/documents`, { limit: 500 }), `dc-order-drafts:${tick}`);
  const runner = useRunner(() => {
    setTick((t) => t + 1);
    ctx.refresh();
  });
  const [add, setAdd] = useState("");
  const [comment, setComment] = useState("");
  const [decision, setDecision] = useState("");
  if (detail.error) return <Notice kind="error">{detail.error}</Notice>;
  const d = detail.data;
  if (!d) return <p className="rwMuted">Loading…</p>;
  const o = d.change_order;
  const draft = o.status === "draft";
  const me = ctx.people?.me ?? "";
  const mine = d.tasks.find((t) => t.assignee_id === me && t.status === "pending");
  const inOrder = new Set(d.revisions.map((r) => r.id));
  const candidates = (drafts.data?.items ?? []).filter((x) => x.latest_status === "draft" && x.latest_revision_id && !inOrder.has(x.latest_revision_id));
  return (
    <>
      <div className="rwActions">
        <Btn label="← All change orders" onClick={onBack} />
      </div>
      {runner.notice}
      <Card title={`${o.number} · ${o.title}`} testId="dc-order" aside={<StatusBadge status={o.status} />}>
        <Details
          items={[
            ["Reason", o.reason],
            ["Impact", o.impact ?? ""],
            ["Priority", o.priority],
            ["Opened by", `${o.created_by}, ${day(o.created_at)}`],
            ["Decided", stamp(o.decided_at)],
            ["Implemented", stamp(o.implemented_at)],
          ]}
        />
        {mine ? (
          <div className="dcDecision" data-testid="dc-order-decision">
            <strong>{mine.kind === "approval" ? "Your approval is needed" : "Your review is needed"}</strong>
            <textarea rows={2} value={decision} onChange={(e) => setDecision(e.target.value)} aria-label="Decision comment" />
            <div className="rwActions">
              <Btn label={mine.kind === "approval" ? "Approve and sign" : "Accept and sign"} primary testId="dc-order-approve" onClick={() => runner.run("approve", async () => (await post(`${API}/tasks/${mine.id}/approve`, { comment: decision || null }), setDecision(""), "Signed and recorded."))} />
              <Btn label="Ask for changes" disabled={!decision.trim()} onClick={() => runner.run("reject", async () => (await post(`${API}/tasks/${mine.id}/reject`, { comment: decision }), setDecision(""), "Signed. The change order went back to draft."))} />
            </div>
          </div>
        ) : null}
        <div className="rwActions">
          {o.status === "in_review" && can(WRITE) ? <Btn label="Withdraw from review" onClick={() => runner.run("withdraw", async () => (await post(`${API}/change-orders/${o.id}/withdraw`), "Back to draft."))} /> : null}
          {draft && can(WRITE) ? <Btn label="Cancel change order" onClick={() => runner.run("cancel", async () => (await post(`${API}/change-orders/${o.id}/cancel`), "Cancelled."))} /> : null}
        </div>
      </Card>
      <Card title="Revisions in this change order" testId="dc-order-revisions">
        <Table
          rows={d.revisions}
          empty="No revisions yet: add the draft revisions this change covers."
          onSelect={(r) => ctx.openRev(String(r.id))}
          columns={[
            { key: "document_number", label: "Document" },
            { key: "version", label: "Version" },
            { key: "title", label: "Title" },
            { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status as string} /> },
            { key: "lines", label: "Changes", render: (r) => `+${r.added} / −${r.removed}` },
            {
              key: "remove",
              label: "",
              render: (r) =>
                draft && can(WRITE) ? (
                  <button
                    type="button"
                    className="rwBtn dcSmall"
                    onClick={(e) => {
                      e.stopPropagation();
                      void runner.run(`rm${r.id}`, async () => (await del(`${API}/change-orders/${o.id}/items/${r.id}`), "Removed from the change order."));
                    }}
                  >
                    Remove
                  </button>
                ) : null,
            },
          ]}
        />
        {draft && can(WRITE) ? (
          <div className="rwActions">
            <select aria-label="Draft revision to add" value={add} onChange={(e) => setAdd(e.target.value)} data-testid="dc-order-add-select">
              <option value="">Add a draft revision…</option>
              {candidates.map((x) => (
                <option key={x.latest_revision_id ?? ""} value={x.latest_revision_id ?? ""}>
                  {x.number} v{x.latest_version} {x.title}
                </option>
              ))}
            </select>
            <Btn label="Add" testId="dc-order-add" disabled={!add} onClick={() => runner.run("add", async () => (await post(`${API}/change-orders/${o.id}/items`, { revision_id: add }), setAdd(""), "Added."))} />
          </div>
        ) : null}
      </Card>
      {draft && can(WRITE) && d.revisions.length ? <RouteForm ctx={ctx} path={`${API}/change-orders/${o.id}/submit`} run={runner.run} /> : null}
      <Card title="Reviews, approvals and signatures">
        <Table<Task>
          rows={d.tasks}
          empty="Not routed yet."
          columns={[
            { key: "round", label: "Round" },
            { key: "kind", label: "Step" },
            { key: "assignee", label: "Person" },
            { key: "status", label: "Status", render: (t) => <StatusBadge status={t.status} /> },
            { key: "comment", label: "Comment" },
          ]}
        />
        <ul className="dcList dcSignatures">
          {d.signatures.map((s) => (
            <li key={s.id}>
              <strong>{s.printed_name}</strong> · {s.meaning} · {stamp(s.signed_at)}
            </li>
          ))}
        </ul>
      </Card>
      <Card title="Comments">
        <ul className="dcList">
          {d.comments.map((c) => (
            <li key={c.id}>
              <strong>{c.author}</strong> {stamp(c.created_at)}: {c.body}
            </li>
          ))}
        </ul>
        <div className="rwActions">
          <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment" aria-label="Comment" />
          <Btn label="Comment" disabled={!comment.trim()} onClick={() => runner.run("comment", async () => (await post(`${API}/change-orders/${o.id}/comments`, { body: comment }), setComment(""), "Comment added."))} />
        </div>
      </Card>
      <ActivityCard rows={d.activity} />
    </>
  );
}

// ------------------------------------------------------------------ training
function TrainingTab({ ctx }: { ctx: Ctx }) {
  const [person, setPerson] = useState("");
  const [status, setStatus] = useState("");
  const [overdue, setOverdue] = useState(false);
  const list = useLoad(() => get<Training[]>(`${API}/training`, { user_id: person || undefined, status: status || undefined, overdue: overdue || undefined }), `dc-training:${person}:${status}:${overdue}:${ctx.tick}`);
  return (
    <Card title="Training records" testId="dc-training">
      <div className="rwFilters dcFilters">
        <select aria-label="Person" value={person} onChange={(e) => setPerson(e.target.value)}>
          <option value="">Everyone</option>
          {(ctx.people?.people ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select aria-label="Training status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Pending and done</option>
          <option value="pending">Pending</option>
          <option value="acknowledged">Read and understood</option>
          <option value="cancelled">Replaced by a newer version</option>
        </select>
        <label className="rwInline">
          <input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)} /> Overdue only
        </label>
      </div>
      <Table<Training>
        rows={list.data}
        loading={list.loading}
        error={list.error}
        empty="No training records."
        onSelect={(t) => ctx.openDoc(t.document_id)}
        columns={[
          { key: "person", label: "Person" },
          { key: "number", label: "Document" },
          { key: "title", label: "Title" },
          { key: "version", label: "Version" },
          { key: "status", label: "Status", render: (t) => <StatusBadge status={t.status} /> },
          { key: "due_date", label: "Due", render: (t) => <span className={t.overdue ? "warnText" : ""}>{day(t.due_date)}</span> },
          { key: "acknowledged_at", label: "Signed", render: (t) => stamp(t.acknowledged_at) },
        ]}
      />
    </Card>
  );
}

// ------------------------------------------------------------------ setup
function SetupTab({ ctx, canSetup }: { ctx: Ctx; canSetup: boolean }) {
  const runner = useRunner(ctx.refresh);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [prefix, setPrefix] = useState("");
  const [months, setMonths] = useState("24");
  const [years, setYears] = useState("15");
  const [training, setTraining] = useState(true);
  return (
    <>
      {runner.notice}
      <Card title="Document types" testId="dc-types">
        <p className="rwMuted">Each type numbers its documents with its own prefix (SOP-0001), sets how often they are reviewed and how long obsolete documents are kept.</p>
        <Table<DocType>
          rows={ctx.types}
          columns={[
            { key: "code", label: "Code" },
            { key: "name", label: "Name" },
            { key: "prefix", label: "Numbering", render: (t) => `${t.prefix}-0001` },
            { key: "review_months", label: "Review every (months)", align: "right" },
            { key: "retention_years", label: "Keep obsolete (years)", align: "right" },
            { key: "training_required", label: "Training", render: (t) => (t.training_required ? "Read and understood" : "None") },
            {
              key: "is_active",
              label: "",
              render: (t) =>
                canSetup ? (
                  <button type="button" className="rwBtn dcSmall" onClick={() => runner.run(t.id, async () => (await put(`${API}/types/${t.id}`, { is_active: !t.is_active }), t.is_active ? `${t.name} retired for new documents.` : `${t.name} in use again.`))}>
                    {t.is_active ? "Retire" : "Use again"}
                  </button>
                ) : t.is_active ? (
                  ""
                ) : (
                  "Retired"
                ),
            },
          ]}
        />
      </Card>
      {canSetup ? (
        <Card title="Add a document type">
          <div className="dcGrid">
            <Field label="Code">
              <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} />
            </Field>
            <Field label="Name">
              <input value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Number prefix">
              <input value={prefix} onChange={(e) => setPrefix(e.target.value.toUpperCase())} />
            </Field>
            <Field label="Review every (months)">
              <input type="number" min={1} value={months} onChange={(e) => setMonths(e.target.value)} />
            </Field>
            <Field label="Keep obsolete documents (years)">
              <input type="number" min={1} value={years} onChange={(e) => setYears(e.target.value)} />
            </Field>
            <label className="rwInline">
              <input type="checkbox" checked={training} onChange={(e) => setTraining(e.target.checked)} /> Read-and-understood training on each new version
            </label>
          </div>
          <Btn
            label="Add type"
            primary
            disabled={!code || !name || !prefix}
            onClick={() =>
              runner.run("type", async () => {
                await post(`${API}/types`, { code, name, prefix, review_months: Number(months), retention_years: Number(years), training_required: training });
                setCode("");
                setName("");
                setPrefix("");
                return "Document type added.";
              })
            }
          />
        </Card>
      ) : null}
    </>
  );
}


type ImportSummary = {
  rows: number;
  documents: number;
  revisions: number;
  files: number;
  by_status: Record<string, number>;
  errors: string[];
  error_count: number;
  preview: { number: string; type: string; title: string; status: string; versions: string[]; files: number }[];
};
type ImportBatch = {
  id: string;
  source_name: string;
  status: string;
  documents: number;
  revisions: number;
  created_by: string;
  created_at: string | null;
  certified_by: string | null;
  certified_at: string | null;
  note: string | null;
  manifest_file_id: string | null;
  files_missing: number;
  files?: { id: string; filename: string; number: string; version: string; attached: boolean }[];
  document_list?: { id: string; number: string; title: string; status: string }[];
  signatures?: Signature[];
};

function ImportTab({ ctx, canSetup, canApprove }: { ctx: Ctx; canSetup: boolean; canApprove: boolean }) {
  const runner = useRunner(ctx.refresh);
  const [manifest, setManifest] = useState<File | null>(null);
  const [source, setSource] = useState("");
  const [summary, setSummary] = useState<ImportSummary | null>(null);
  const [open, setOpen] = useState("");
  const batches = useLoad(() => get<ImportBatch[]>(`${API}/imports`), `dc-imports:${ctx.tick}`);
  if (open) return <ImportPanel ctx={ctx} batchId={open} canSetup={canSetup} canApprove={canApprove} onBack={() => setOpen("")} />;
  const form = () => {
    const f = new FormData();
    if (manifest) f.append("manifest", manifest);
    return f;
  };
  return (
    <>
      {runner.notice}
      <Card title="Import your existing quality management system" testId="dc-import">
        <p className="rwMuted">
          Bring in every controlled document with its whole revision history. List one row per revision in the manifest (CSV or Excel): number, title, type, version, status, effective date, who approved it and when, reason for change and the file names. Check it first; nothing is written until you import. Imported documents stay locked until a second person checks them against the previous system and certifies the import with an electronic signature. After that you keep revising them here; letter revisions continue (C → D).
        </p>
        <div className="rwActions">
          <Btn label="Download the manifest template" onClick={() => void openFile(`${API}/imports/template`, "qms-import-template.csv", false)} testId="dc-import-template" />
        </div>
        {canSetup ? (
          <div className="dcGrid">
            <Field label="Manifest (CSV or Excel)">
              <input type="file" accept=".csv,.xlsx,.xls" data-testid="dc-import-manifest" onChange={(e) => { setManifest(e.target.files?.[0] ?? null); setSummary(null); }} />
            </Field>
            <Field label="Previous system (name)">
              <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. Paper QMS binder, previous eQMS" />
            </Field>
          </div>
        ) : (
          <Notice kind="info">Importing needs the permission {SETUP}.</Notice>
        )}
        {canSetup ? (
          <div className="rwActions">
            <Btn label="Check manifest" disabled={!manifest} busy={runner.busy === "preview"} testId="dc-import-check" onClick={() => runner.run("preview", async () => { const r = await upload<ImportSummary>(`${API}/imports/preview`, form()); setSummary(r); return r.error_count ? `${r.error_count} problem(s) to fix before importing.` : `Ready: ${r.documents} documents, ${r.revisions} revisions, ${r.files} files.`; })} />
            <Btn label="Import" primary disabled={!manifest || !summary || summary.error_count > 0} busy={runner.busy === "import"} testId="dc-import-run" onClick={() => runner.run("import", async () => { const f = form(); f.append("source_name", source); const b = await upload<ImportBatch>(`${API}/imports`, f); setSummary(null); setManifest(null); setOpen(b.id); return `Imported ${b.documents} documents. Upload their files, then ask a second person to certify.`; })} />
          </div>
        ) : null}
        {summary ? (
          <>
            <p>
              {summary.documents} documents · {summary.revisions} revisions · {summary.files} files · effective {summary.by_status.effective ?? 0} · obsolete {summary.by_status.obsolete ?? 0} · draft {summary.by_status.draft ?? 0}
            </p>
            {summary.errors.length ? (
              <Notice kind="error">
                <ul className="dcList">
                  {summary.errors.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              </Notice>
            ) : null}
            <Table<ImportSummary["preview"][number]>
              rows={summary.preview}
              columns={[
                { key: "number", label: "Number" },
                { key: "type", label: "Type" },
                { key: "title", label: "Title" },
                { key: "status", label: "Status", render: (d) => <StatusBadge status={d.status} /> },
                { key: "versions", label: "History", render: (d) => d.versions.join(" → ") },
                { key: "files", label: "Files", align: "right" },
              ]}
            />
          </>
        ) : null}
      </Card>
      <Card title="Imports" testId="dc-imports">
        <Table<ImportBatch>
          rows={batches.data ?? []}
          onSelect={(b) => setOpen(b.id)}
          columns={[
            { key: "source_name", label: "From" },
            { key: "status", label: "Status", render: (b) => <span className={`rwBadge ${b.status === "certified" ? "good" : b.status === "open" ? "warn" : "neutral"}`}>{b.status === "open" ? "Waiting for certification" : label(b.status)}</span> },
            { key: "documents", label: "Documents", align: "right" },
            { key: "revisions", label: "Revisions", align: "right" },
            { key: "files_missing", label: "Files missing", align: "right" },
            { key: "created_by", label: "Imported by" },
            { key: "created_at", label: "On", render: (b) => stamp(b.created_at) },
            { key: "certified_by", label: "Certified by", render: (b) => (b.certified_by ? `${b.certified_by}, ${stamp(b.certified_at)}` : "") },
          ]}
        />
      </Card>
    </>
  );
}

function ImportPanel({ ctx, batchId, canSetup, canApprove, onBack }: { ctx: Ctx; batchId: string; canSetup: boolean; canApprove: boolean; onBack: () => void }) {
  const runner = useRunner(ctx.refresh);
  const [note, setNote] = useState("");
  const [files, setFiles] = useState<FileList | null>(null);
  const batch = useLoad(() => get<ImportBatch>(`${API}/imports/${batchId}`), `dc-import:${batchId}:${ctx.tick}`);
  const b = batch.data;
  if (!b) return batch.error ? <Notice kind="error">{batch.error}</Notice> : <p className="rwMuted">Loading…</p>;
  const isOpen = b.status === "open";
  return (
    <>
      <div className="rwActions">
        <Btn label="← All imports" onClick={onBack} />
        {b.manifest_file_id ? <Btn label="Manifest" onClick={() => void openFile(`/api/v1/files/${b.manifest_file_id}/content`, "manifest.csv", false)} /> : null}
      </div>
      {runner.notice}
      <Card title={`Import from ${b.source_name}`} testId="dc-import-batch">
        <p>
          <span className={`rwBadge ${b.status === "certified" ? "good" : isOpen ? "warn" : "neutral"}`}>{isOpen ? "Waiting for certification" : label(b.status)}</span> {b.documents} documents · {b.revisions} revisions · imported by {b.created_by} on {stamp(b.created_at)}
          {b.certified_by ? ` · certified by ${b.certified_by} on ${stamp(b.certified_at)}` : ""}
        </p>
        {b.note ? <p className="rwMuted">Certification note: {b.note}</p> : null}
        {b.signatures?.length ? (
          <ul className="dcSignatures">
            {b.signatures.map((s) => (
              <li key={s.id}>
                {s.printed_name} · {s.meaning} · {stamp(s.signed_at)} · <span className="dcCode">{s.signature_hash.slice(0, 16)}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </Card>
      <Card title={`Files (${b.files_missing} missing)`} testId="dc-import-files">
        {isOpen && canSetup ? (
          <div className="dcInlineForm">
            <input type="file" multiple data-testid="dc-import-file-input" onChange={(e) => setFiles(e.target.files)} />
            <Btn label="Upload files" disabled={!files?.length} busy={runner.busy === "files"} testId="dc-import-upload" onClick={() => runner.run("files", async () => { const f = new FormData(); Array.from(files ?? []).forEach((x) => f.append("files", x)); const r = await upload<{ attached: string[]; not_in_manifest: string[]; files_missing: number }>(`${API}/imports/${b.id}/files`, f); setFiles(null); return `Attached ${r.attached.length} file(s).${r.not_in_manifest.length ? ` Not in the manifest: ${r.not_in_manifest.join(", ")}.` : ""} ${r.files_missing} still missing.`; })} />
          </div>
        ) : null}
        <Table<NonNullable<ImportBatch["files"]>[number]>
          rows={b.files ?? []}
          columns={[
            { key: "number", label: "Document" },
            { key: "version", label: "Version" },
            { key: "filename", label: "File" },
            { key: "attached", label: "", render: (f) => (f.attached ? <span className="rwBadge good">Attached</span> : <span className="rwBadge warn">Missing</span>) },
          ]}
        />
      </Card>
      <Card title="Documents in this import">
        <Table<NonNullable<ImportBatch["document_list"]>[number]>
          rows={b.document_list ?? []}
          onSelect={(d) => ctx.openDoc(d.id)}
          columns={[
            { key: "number", label: "Number" },
            { key: "title", label: "Title" },
            { key: "status", label: "Status", render: (d) => <StatusBadge status={d.status} /> },
          ]}
        />
      </Card>
      {isOpen ? (
        <Card title="Certify or cancel">
          <p className="rwMuted">
            Certify only after comparing the imported documents, versions, approvals and files with the previous system. A person other than the importer signs; the documents are then released for change control here. Cancelling removes the uncertified documents; the manifest and audit trail are kept.
          </p>
          {canApprove ? (
            <>
              <Field label="Certification note (what was compared)">
                <textarea className="dcText" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
              </Field>
              <div className="rwActions">
                <Btn label="Certify import (signed)" primary disabled={b.files_missing > 0} busy={runner.busy === "certify"} testId="dc-import-certify" onClick={() => runner.run("certify", async () => (await post(`${API}/imports/${b.id}/certify`, { note }), "Import certified and signed."))} />
              </div>
            </>
          ) : null}
          {canSetup ? (
            <div className="rwActions">
              <Btn label="Cancel import" busy={runner.busy === "cancel"} testId="dc-import-cancel" onClick={() => { if (window.confirm("Remove the documents of this uncertified import?")) void runner.run("cancel", async () => (await post(`${API}/imports/${b.id}/cancel`, {}), "Import cancelled.")); }} />
            </div>
          ) : null}
        </Card>
      ) : null}
    </>
  );
}
