/** The ready-made workspace of an evaluation copy (Windows installer); null everywhere else. */
export type EvaluationUser = { name: string; role: string; email: string; password: string };
export type Evaluation = { company: string; users: EvaluationUser[] };

let cached: Promise<Evaluation | null> | null = null;

export function loadEvaluation(): Promise<Evaluation | null> {
  if (!cached) {
    cached = fetch("/api/evaluation", { cache: "no-store" })
      .then(async (r) => (r.ok ? ((await r.json()) as Evaluation) : null))
      .then((e) => (e && Array.isArray(e.users) && e.users.length ? e : null))
      .catch(() => null);
  }
  return cached;
}
