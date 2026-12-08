// Formatting and naming shared by the components.

import type { Decision, Outcome, Result, Review, RunView } from "./api";

/** Money with two decimals. A missing currency is treated as USD, as the backend does. */
export function money(value: number | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined) return "—";
  const code = (currency || "USD").toUpperCase();
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: code,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value);
  } catch {
    // Not an ISO currency code (the document said something odd): show it beside the number.
    return `${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${code}`;
  }
}

/** A quantity as printed: no forced decimals. */
export function quantity(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString("en-US", { maximumFractionDigits: 3 });
}

export function percent(fraction: number): string {
  return `${(fraction * 100).toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
}

export function dateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

// --- the four stages ---------------------------------------------------------

export type StageKey = "extract" | "validate" | "approval" | "outcome";

/** Which stage each graph node belongs to, and a plain name for it. */
export const NODES: Record<string, { stage: StageKey; label: string }> = {
  read_file: { stage: "extract", label: "Reading the file" },
  extractor: { stage: "extract", label: "Extracting the invoice" },
  extraction_gate: { stage: "extract", label: "Checking the extraction" },
  validation_agent: { stage: "validate", label: "Looking up inventory" },
  validation_gate: { stage: "validate", label: "Checking against the rules" },
  approver: { stage: "approval", label: "Approver is deciding" },
  critic: { stage: "approval", label: "Critic is reviewing" },
  human_approval: { stage: "outcome", label: "Asking a person" },
  pay: { stage: "outcome", label: "Paying" },
  record_rejection: { stage: "outcome", label: "Recording the rejection" },
};

export const STAGE_NAMES: Record<StageKey, string> = {
  extract: "Extract",
  validate: "Validate",
  approval: "Approval",
  outcome: "Outcome",
};

/** The stage a running node belongs to, or null. */
export function stageOf(node: string | null | undefined): StageKey | null {
  return node ? (NODES[node]?.stage ?? null) : null;
}

export function nodeLabel(node: string): string {
  return NODES[node]?.label ?? node.replaceAll("_", " ");
}

/**
 * How far a run got with one of the three stages the page draws, read only from
 * what the API returned: "active" while its node runs, "done" once its first node
 * has run, "pending" if the run may still get there, "skipped" if it ended without it.
 */
export type StageState = "done" | "active" | "pending" | "skipped";

const FIRST_NODE = {
  extract: "extractor",
  validate: "validation_agent",
  approval: "approver",
};

export function stageState(view: RunView, stage: keyof typeof FIRST_NODE): StageState {
  const moving = view.status === "queued" || view.status === "running";
  if (view.status === "running" && stageOf(view.node) === stage) return "active";
  if (view.timeline.some((entry) => entry.node === FIRST_NODE[stage])) return "done";
  return moving ? "pending" : "skipped";
}

// --- words for the approver, the critic and the outcome -----------------------

export const RECOMMENDATIONS: Record<Decision["recommendation"], string> = {
  approve: "Recommends approving",
  reject: "Recommends rejecting",
  escalate: "Recommends asking a person",
};

export const VERDICTS: Record<Review["verdict"], string> = {
  agree: "Agrees",
  revise: "Asks for a revision",
};

export const DECIDED_BY: Record<Outcome["decided_by"], string> = {
  rules: "The rules",
  "rules + model": "The rules and the approver",
  person: "A person",
};

// --- result chips -------------------------------------------------------------

export const RESULT_LABELS: Record<Result, string> = {
  PAID: "Paid",
  REJECTED: "Rejected",
  WAITING: "Needs approval",
  RUNNING: "Running",
  QUEUED: "Queued",
  FAILED: "Failed",
  UNCONFIRMED: "Unconfirmed",
};
