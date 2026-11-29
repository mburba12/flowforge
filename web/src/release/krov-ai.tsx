"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { labelOf } from "@/lib/modules";

import { errorText, get, streamJson } from "./client";

/**
 * Krov AI: a chat panel on every signed-in screen. It answers questions about Krov
 * WorkAgent and the person's own data, and links to the right screen. It never changes
 * anything; the model runs on the company's own server.
 */

type Message = { role: "user" | "assistant"; content: string };

const SUGGESTIONS = ["How is my business doing?", "How do I import a bank statement?", "Which customers owe me money?", "How do I run payroll?"];

/** Minimal, safe formatting: paragraphs, bullet and numbered lists, **bold**, and links to app screens. */
function inline(text: string, key: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const pattern = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let i = 0;
  while ((match = pattern.exec(text))) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    if (match[1] !== undefined) {
      const href = match[2];
      // Only links inside the app: an answer can never send someone to another site.
      parts.push(
        href.startsWith("/") && !href.startsWith("//") ? (
          <Link key={`${key}-${i++}`} href={href as never}>
            {match[1]}
          </Link>
        ) : (
          match[1]
        ),
      );
    } else {
      parts.push(<b key={`${key}-${i++}`}>{match[3]}</b>);
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export function Formatted({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const items = list.items.map((t, i) => <li key={i}>{inline(t, `li${blocks.length}-${i}`)}</li>);
    blocks.push(list.ordered ? <ol key={blocks.length}>{items}</ol> : <ul key={blocks.length}>{items}</ul>);
    list = null;
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const bullet = /^[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      const ordered = !!numbered;
      if (!list || list.ordered !== ordered) {
        flush();
        list = { ordered, items: [] };
      }
      list.items.push((bullet ?? numbered)![1]);
      continue;
    }
    flush();
    if (line) blocks.push(<p key={blocks.length}>{inline(line.replace(/^#+\s*/, ""), `p${blocks.length}`)}</p>);
  }
  flush();
  return <>{blocks}</>;
}

export function KrovAI() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [available, setAvailable] = useState<boolean | null>(null);
  const abort = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || available !== null) return;
    get<{ available: boolean }>("/api/v1/assistant/status")
      .then((s) => setAvailable(s.available))
      .catch(() => setAvailable(false));
  }, [open, available]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, status]);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const history: Message[] = [...messages, { role: "user", content: text }];
    setMessages([...history, { role: "assistant", content: "" }]);
    setDraft("");
    setError("");
    setBusy(true);
    setStatus("Reading your question…");
    const controller = new AbortController();
    abort.current = controller;
    // Where the person is helps answer "what is this screen?".
    const where = path.startsWith("/modules/") ? ` (I'm on the ${labelOf(path.split("/")[2])} screen.)` : "";
    try {
      await streamJson(
        "/api/v1/assistant/chat",
        { messages: history.map((m, i) => (i === history.length - 1 ? { ...m, content: `${m.content}${where}` } : m)).slice(-8) },
        (event) => {
          if (event.type === "status") setStatus(event.text);
          else if (event.type === "token") {
            setStatus("");
            setMessages((all) => {
              const copy = [...all];
              const lastIndex = copy.length - 1;
              copy[lastIndex] = { role: "assistant", content: copy[lastIndex].content + event.text };
              return copy;
            });
          } else if (event.type === "error") setError(event.text);
        },
        controller.signal,
      );
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) setError(errorText(e));
    } finally {
      setBusy(false);
      setStatus("");
      abort.current = null;
      // Drop an empty answer bubble (error or stopped before any text).
      setMessages((all) => (all.length && all[all.length - 1].role === "assistant" && !all[all.length - 1].content ? all.slice(0, -1) : all));
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  return (
    <>
      <button type="button" className={`krovAiButton${open ? " open" : ""}`} onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="krov-ai-button">
        <span aria-hidden="true">✦</span> Krov AI
      </button>
      {open ? (
        <section className="krovAi" role="dialog" aria-label="Krov AI" data-testid="krov-ai">
          <header>
            <div>
              <b>Krov AI</b>
              <span className="rwMuted small">Answers about Krov WorkAgent and your data. Runs on your company&apos;s own server.</span>
            </div>
            <button type="button" className="rwBtn" onClick={() => setOpen(false)} aria-label="Close Krov AI">
              ✕
            </button>
          </header>
          <div className="krovAiLog" aria-live="polite">
            {messages.length === 0 ? (
              <div className="krovAiWelcome">
                <p>Hi! Ask me how to do anything in Krov WorkAgent, or about your own figures. I can&apos;t change anything — I&apos;ll show you where to go.</p>
                <div className="krovAiSuggest">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} type="button" className="rwBtn" disabled={busy || available === false} onClick={() => void ask(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}
            {messages.map((m, i) => (
              <div key={i} className={`krovAiMsg ${m.role}`} data-testid={`krov-ai-${m.role}`}>
                {m.role === "assistant" ? <Formatted text={m.content} /> : m.content}
              </div>
            ))}
            {status ? (
              <div className="krovAiStatus rwMuted small" data-testid="krov-ai-status">
                <span className="krovAiDots" aria-hidden="true" /> {status}
              </div>
            ) : null}
            {available === false ? (
              <div className="rwNotice info">Krov AI isn&apos;t running on this server right now. Everything else works as usual.</div>
            ) : null}
            {error ? <div className="rwNotice error">{error}</div> : null}
            <div ref={end} />
          </div>
          <form onSubmit={submit} className="krovAiInput">
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void ask(draft);
                }
              }}
              placeholder="Ask Krov AI…"
              rows={2}
              maxLength={1500}
              aria-label="Your question for Krov AI"
              data-testid="krov-ai-input"
            />
            {busy ? (
              <button type="button" className="rwBtn" onClick={() => abort.current?.abort()}>
                Stop
              </button>
            ) : (
              <button type="submit" className="rwBtn primary" disabled={!draft.trim() || available === false} data-testid="krov-ai-send">
                Ask
              </button>
            )}
          </form>
          <p className="krovAiFoot rwMuted small">Answers can be wrong — check figures on the screen it links to.</p>
        </section>
      ) : null}
    </>
  );
}
