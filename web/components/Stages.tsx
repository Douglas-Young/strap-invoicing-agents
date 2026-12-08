// The body of each of the three stages, and the outcome shown above them. Each
// reads only from the run's view, and copes with a stage still in progress
// (some fields not filled in yet). A fact the run's header already shows
// (invoice number, vendor, total) is not repeated here.

import type { ReactNode } from "react";
import type { Correction, Finding, Invoice, LineMatch, RunView } from "@/lib/api";
import {
  DECIDED_BY,
  RECOMMENDATIONS,
  STAGE_NAMES,
  VERDICTS,
  money,
  nodeLabel,
  percent,
  quantity,
  stageOf,
} from "@/lib/format";
import Findings from "./Findings";

type StageBodyProps = { view: RunView; active: boolean };

// --- 1. Extract ----------------------------------------------------------------

export function ExtractStage({ view, active }: StageBodyProps) {
  const { invoice, extraction } = view;
  return (
    <>
      {extraction.attempts > 1 && <Meta>{extraction.attempts} attempts</Meta>}
      {invoice ? (
        <>
          <InvoiceFields invoice={invoice} />
          <LineItems invoice={invoice} />
          <Corrections corrections={invoice.corrections} />
          {invoice.notes && (
            <Part title="Notes on the document">
              <p className="whitespace-pre-line text-sm text-neutral-800">{invoice.notes}</p>
            </Part>
          )}
        </>
      ) : (
        <p className="text-sm text-neutral-600">
          {active ? "Reading the invoice…" : "No invoice could be read from this file."}
        </p>
      )}
      <Checks findings={extraction.findings} active={active} />
    </>
  );
}

function InvoiceFields({ invoice }: { invoice: Invoice }) {
  return (
    <dl className="grid grid-cols-1 gap-x-8 gap-y-3 text-sm sm:grid-cols-3">
      <Field label="Invoice date">
        <DateValue value={invoice.invoice_date} printed={invoice.invoice_date_text} />
      </Field>
      <Field label="Due date">
        <DateValue value={invoice.due_date} printed={invoice.due_date_text} />
      </Field>
      <Field label="Payment terms">{invoice.payment_terms ?? "—"}</Field>
      {invoice.is_revision && <Field label="Revision">Yes, the document says it is revised</Field>}
    </dl>
  );
}

/** A normalized date, with the printed text beside it when they differ. */
function DateValue({ value, printed }: { value: string | null; printed: string | null }) {
  if (!value && !printed) return <>—</>;
  if (!value) return <>Not a valid date (printed “{printed}”)</>;
  return (
    <>
      {value}
      {printed && printed !== value && <span className="text-neutral-500"> (printed “{printed}”)</span>}
    </>
  );
}

function LineItems({ invoice }: { invoice: Invoice }) {
  const { currency } = invoice;
  const hasNotes = invoice.line_items.some((item) => item.note);
  return (
    <Part title="Line items">
      {invoice.line_items.length === 0 ? (
        <p className="text-sm text-neutral-600">No line items.</p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>#</Th>
              <Th>Description</Th>
              <Th right>Quantity</Th>
              <Th right>Unit price</Th>
              <Th right>Amount</Th>
              {hasNotes && <Th>Note</Th>}
            </tr>
          </thead>
          <tbody>
            {invoice.line_items.map((item, index) => (
              <tr key={index} className="border-t border-neutral-100">
                <Td muted>{index + 1}</Td>
                <Td>{item.description}</Td>
                <Td right>{quantity(item.quantity)}</Td>
                <Td right>{money(item.unit_price, currency)}</Td>
                <Td right>{money(item.amount, currency)}</Td>
                {hasNotes && <Td muted>{item.note ?? ""}</Td>}
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {/* Only the amounts the document states; the total is always shown. */}
      <dl className="ml-auto mt-3 grid max-w-xs grid-cols-[1fr_auto] gap-y-1 text-sm tabular-nums">
        {invoice.subtotal !== null && (
          <>
            <dt className="text-neutral-600">Subtotal</dt>
            <dd className="pl-6 text-right">{money(invoice.subtotal, currency)}</dd>
          </>
        )}
        {invoice.tax !== null && (
          <>
            <dt className="text-neutral-600">Tax{invoice.tax_rate !== null && ` (${percent(invoice.tax_rate)})`}</dt>
            <dd className="pl-6 text-right">{money(invoice.tax, currency)}</dd>
          </>
        )}
        {invoice.shipping !== null && (
          <>
            <dt className="text-neutral-600">Shipping</dt>
            <dd className="pl-6 text-right">{money(invoice.shipping, currency)}</dd>
          </>
        )}
        <dt className="border-t border-neutral-200 pt-1 font-semibold">Total</dt>
        <dd className="pl-6 border-t border-neutral-200 pt-1 text-right font-semibold">{money(invoice.total, currency)}</dd>
      </dl>
    </Part>
  );
}

/**
 * What the extractor changed while reading, one quiet line each. A repair
 * (damaged text it had to guess at) is also raised as a flag by the check below.
 */
function Corrections({ corrections }: { corrections: Correction[] }) {
  if (corrections.length === 0) return null;
  return (
    <Part title="Corrections">
      <ul className="space-y-1 text-sm text-neutral-600">
        {corrections.map((c, index) => (
          <li key={index}>
            {c.field}: printed “{c.original}”, read as “{c.corrected}”
            {c.kind === "repair" && <span className="text-amber-800"> (damaged text, so this is a guess)</span>}
          </li>
        ))}
      </ul>
    </Part>
  );
}

// --- 2. Validate -----------------------------------------------------------------

/** One row per invoice line: the inventory item it was matched to, and the quantity beside the stock. */
export function ValidateStage({ view, active }: StageBodyProps) {
  const { attempts, lookups, matches, findings } = view.validation;
  // The stock comes from the agent's own lookups of the inventory database.
  const stockOf = (item: string | null) => lookups.find((lookup) => lookup.found && lookup.item === item)?.stock ?? null;
  return (
    <>
      {attempts > 1 && <Meta>{attempts} attempts</Meta>}
      {matches.length === 0 ? (
        <p className="text-sm text-neutral-600">{active ? "Looking up the inventory…" : "No lines were matched."}</p>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Line</Th>
              <Th>On the invoice</Th>
              <Th>Inventory item</Th>
              <Th>Match</Th>
              <Th right>Quantity</Th>
              <Th right>In stock</Th>
            </tr>
          </thead>
          <tbody>
            {matches.map((match) => (
              <tr key={match.line_index} className="border-t border-neutral-100">
                <Td muted>{match.line_index}</Td>
                <Td>{match.description}</Td>
                <Td>{match.item ?? "—"}</Td>
                <Td>
                  <MatchBadge match={match.match} />
                </Td>
                <Td right>{quantity(match.quantity)}</Td>
                <Td right>{quantity(stockOf(match.item))}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <Checks findings={findings} active={active} />
    </>
  );
}

const MATCH_BADGES: Record<LineMatch["match"], { label: string; style: string }> = {
  exact: { label: "Exact", style: "border-neutral-300 text-neutral-700" },
  inferred: { label: "Guessed", style: "border-amber-500 bg-amber-50 text-amber-900" },
  none: { label: "Unknown", style: "border-red-300 bg-red-50 text-red-800" },
};

function MatchBadge({ match }: { match: LineMatch["match"] }) {
  const { label, style } = MATCH_BADGES[match];
  return <span className={`rounded border px-1.5 py-px text-xs font-medium ${style}`}>{label}</span>;
}

// --- 3. Approval -----------------------------------------------------------------

/** Each round is the approver's recommendation followed by the critic's answer to it. */
export function ApprovalStage({ view, active }: StageBodyProps) {
  const { decisions, reviews, error } = view.approval;
  const rounds = Math.max(decisions.length, reviews.length);
  return (
    <>
      {rounds === 0 ? (
        <p className="text-sm text-neutral-600">{active ? "The approver is deciding…" : "No recommendation was made."}</p>
      ) : (
        <ol className="space-y-5">
          {Array.from({ length: rounds }, (_, round) => {
            const decision = decisions[round];
            const review = reviews[round];
            return (
              <li key={round} className="space-y-3">
                {rounds > 1 && <p className="text-xs font-semibold text-neutral-500">Round {round + 1}</p>}
                {decision && (
                  <Speaker who="Approver" headline={RECOMMENDATIONS[decision.recommendation]}>
                    <p>{decision.reasoning}</p>
                    <Bullets items={decision.concerns} label="Concerns" />
                  </Speaker>
                )}
                {review ? (
                  <Speaker who="Critic" headline={VERDICTS[review.verdict]}>
                    <Bullets items={review.objections} label="Objections" />
                  </Speaker>
                ) : (
                  active && <Speaker who="Critic" headline="Reviewing…" />
                )}
              </li>
            );
          })}
        </ol>
      )}
      {error && <p className="text-sm text-red-800">The approval step could not finish: {error}</p>}
    </>
  );
}

function Speaker({ who, headline, children }: { who: string; headline: string; children?: ReactNode }) {
  return (
    <div className="grid grid-cols-[5.5rem_1fr] gap-3 text-sm">
      <span className="pt-px font-medium text-neutral-500">{who}</span>
      <div className="space-y-1 border-l-2 border-neutral-200 pl-3 text-neutral-800">
        <p className="font-medium text-neutral-900">{headline}</p>
        {children}
      </div>
    </div>
  );
}

function Bullets({ items, label }: { items: string[]; label: string }) {
  if (items.length === 0) return null;
  return (
    <ul aria-label={label} className="list-disc space-y-0.5 pl-5">
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </ul>
  );
}

// --- The outcome, shown above the stages ---------------------------------------------

/** What is running now, or how the run ended and who decided. */
export function OutcomeSummary({ view }: { view: RunView }) {
  const { status, outcome, human_decision: person } = view;

  if (status === "queued") {
    return <p className="text-sm text-neutral-700">Queued. It starts when the run ahead of it finishes.</p>;
  }
  if (status === "running") {
    const stage = stageOf(view.node);
    return (
      <p className="text-sm text-neutral-700">
        {view.node && stage ? (
          <>
            Running now: <span className="font-medium">{STAGE_NAMES[stage]}</span>, {nodeLabel(view.node).toLowerCase()}.
          </>
        ) : (
          "Starting…"
        )}
      </p>
    );
  }
  if (status === "waiting") {
    return <p className="font-medium text-neutral-900">Waiting for your decision.</p>;
  }

  return (
    <>
      {outcome ? (
        <p className="font-medium text-neutral-900">{outcome.summary}</p>
      ) : (
        <p className="font-medium text-neutral-900">The run stopped before it reached an outcome.</p>
      )}
      {view.error && <p className="text-sm text-red-800">Error: {view.error}</p>}
      {outcome && (
        <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1.5 text-sm">
          <dt className="text-neutral-600">Decided by</dt>
          <dd>{DECIDED_BY[outcome.decided_by]}</dd>
          {person && (
            <>
              <dt className="text-neutral-600">Their decision</dt>
              <dd>{person.approved ? "Approved" : "Rejected"}</dd>
              {person.note && (
                <>
                  <dt className="text-neutral-600">Their note</dt>
                  <dd>“{person.note}”</dd>
                </>
              )}
            </>
          )}
          {outcome.reasons.length > 0 && (
            <>
              <dt className="text-neutral-600">Reasons</dt>
              {/* The rule names, in words: "exceeds_stock" reads "exceeds stock". */}
              <dd>{outcome.reasons.map((reason) => reason.replaceAll("_", " ")).join(", ")}</dd>
            </>
          )}
        </dl>
      )}
    </>
  );
}

// --- small layout pieces ------------------------------------------------------------

/** What the code check after a model step found: its findings, or one quiet line when there are none. */
function Checks({ findings, active }: { findings: Finding[]; active: boolean }) {
  if (findings.length === 0) {
    return <p className="text-sm text-neutral-500">{active ? "Not checked yet." : "No problems found."}</p>;
  }
  return (
    <Part title="Findings">
      <Findings findings={findings} />
    </Part>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h4 className="mb-2 text-sm font-semibold text-neutral-700">{title}</h4>
      {children}
    </div>
  );
}

function Meta({ children }: { children: ReactNode }) {
  return <p className="text-sm text-neutral-600">{children}</p>;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-neutral-500">{label}</dt>
      <dd className="text-neutral-900">{children}</dd>
    </div>
  );
}

function Table({ children }: { children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm tabular-nums">{children}</table>
    </div>
  );
}

function Th({ children, right }: { children: ReactNode; right?: boolean }) {
  return (
    <th className={`px-2 py-1.5 text-xs font-medium text-neutral-500 ${right ? "text-right" : "text-left"}`}>
      {children}
    </th>
  );
}

function Td({ children, right, muted }: { children: ReactNode; right?: boolean; muted?: boolean }) {
  return (
    <td className={`px-2 py-1.5 align-top ${right ? "text-right whitespace-nowrap" : ""} ${muted ? "text-neutral-500" : ""}`}>
      {children}
    </td>
  );
}
