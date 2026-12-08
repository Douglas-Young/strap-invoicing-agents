// Types for the JSON the Strap backend returns, and small fetch helpers.
// The shapes mirror Runner.view() and Runner.summaries() in strap/runner.py.
// Every request goes to /api/..., which next.config.ts proxies to the backend.

export type Status = "queued" | "running" | "waiting" | "done" | "failed";

export type Result =
  | "QUEUED"
  | "RUNNING"
  | "WAITING"
  | "PAID"
  | "REJECTED"
  | "UNCONFIRMED"
  | "FAILED";

/** Something a gate found. Blocking findings reject; the others are flags that send the invoice to a person. */
export type Finding = { code: string; blocking: boolean; message: string };

export type LineItem = {
  description: string;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
  note: string | null;
};

/** A value the extractor changed: "reformat" is cosmetic, "repair" means damaged text was guessed at. */
export type Correction = {
  field: string;
  original: string;
  corrected: string;
  kind: "reformat" | "repair";
};

export type Invoice = {
  invoice_number: string | null;
  vendor: string | null;
  invoice_date: string | null;
  invoice_date_text: string | null;
  due_date: string | null;
  due_date_text: string | null;
  currency: string | null;
  line_items: LineItem[];
  subtotal: number | null;
  tax: number | null;
  tax_rate: number | null;
  shipping: number | null;
  total: number | null;
  payment_terms: string | null;
  notes: string | null;
  is_revision: boolean;
  corrections: Correction[];
};

/** One inventory lookup the validation agent made. */
export type Lookup = {
  query: string;
  found: boolean;
  item: string | null;
  stock: number | null;
  similar: string[];
};

/** "inferred" is a guess; "none" means no inventory item matched. */
export type LineMatch = {
  line_index: number;
  description: string;
  item: string | null;
  match: "exact" | "inferred" | "none";
  quantity: number | null;
};

export type Decision = {
  recommendation: "approve" | "reject" | "escalate";
  reasoning: string;
  concerns: string[];
};

export type Review = { verdict: "agree" | "revise"; objections: string[] };

/** What a person is shown when a run pauses for approval. `total` arrives already formatted. */
export type ApprovalCard = {
  invoice_number: string | null;
  vendor: string | null;
  total: string;
  currency: string;
  reasons: Finding[];
  recommendation: Decision | null;
  review: Review | null;
};

export type Outcome = {
  status: "PAID" | "REJECTED" | "UNCONFIRMED";
  summary: string;
  reasons: string[];
  decided_by: "rules" | "rules + model" | "person";
};

export type TimelineEntry = {
  node: string;
  kind: "code" | "model";
  attempt: number;
  ms: number;
  tokens_in: number;
  tokens_out: number;
  summary: string;
};

/** GET /runs/{id}: everything about one run. */
export type RunView = {
  run_id: string;
  file: string;
  source: string;
  created_at: string;
  status: Status;
  result: Result;
  error: string | null;
  /** While running: the node in progress. */
  node: string | null;
  model: string;
  invoice: Invoice | null;
  extraction: { attempts: number; findings: Finding[] };
  validation: {
    attempts: number;
    lookups: Lookup[];
    matches: LineMatch[];
    findings: Finding[];
  };
  approval: { decisions: Decision[]; reviews: Review[]; error: string | null };
  card: ApprovalCard | null;
  human_decision: { approved: boolean; note: string } | null;
  outcome: Outcome | null;
  timeline: TimelineEntry[];
};

/** GET /runs: one inbox row. */
export type RunSummary = {
  run_id: string;
  file: string | null;
  created_at: string;
  status: Status;
  result: Result;
  node: string | null;
  invoice_number: string | null;
  vendor: string | null;
  total: number | null;
  currency: string | null;
};

/** A run that is still moving; the page polls while any run is in this state. */
export function isActive(status: Status): boolean {
  return status === "queued" || status === "running";
}

/** An error with the HTTP status (0 when the request never got an answer). */
export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const UNREACHABLE = "The Strap service is not reachable. Check that the backend is running on port 8000.";

/** The backend sends `{detail: "..."}` on errors. The proxy sends plain text when the backend is down. */
async function errorFrom(response: Response): Promise<ApiError> {
  let detail: unknown = null;
  try {
    detail = (await response.json())?.detail;
  } catch {
    // Not JSON: most likely the proxy could not reach the backend.
  }
  if (typeof detail === "string" && detail) return new ApiError(response.status, detail);
  if (response.status >= 500) return new ApiError(response.status, UNREACHABLE);
  return new ApiError(response.status, `The request failed (HTTP ${response.status}).`);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()) as T;
}

/** A message fit to show a person, whatever was thrown. */
export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export const api = {
  samples: () => request<string[]>("/samples"),
  runs: () => request<RunSummary[]>("/runs"),
  run: (id: string) => request<RunView>(`/runs/${encodeURIComponent(id)}`),

  startSample(name: string) {
    const form = new FormData();
    form.append("sample", name);
    return request<{ run_id: string }>("/runs", { method: "POST", body: form });
  },

  upload(file: File) {
    const form = new FormData();
    form.append("file", file);
    return request<{ run_id: string }>("/runs", { method: "POST", body: form });
  },

  /** Returns the updated run. Fails with 409 if the run is not waiting. */
  decide(id: string, approved: boolean, note: string) {
    return request<RunView>(`/runs/${encodeURIComponent(id)}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved, note }),
    });
  },

  /** Clears every run. Fails with 409 while a run is in progress. */
  reset: () => request<{ ok: boolean }>("/reset", { method: "POST" }),
};
