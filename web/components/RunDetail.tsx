import type { ReactNode } from "react";
import type { RunView } from "@/lib/api";
import { dateTime, money, nodeLabel, stageState, type StageState } from "@/lib/format";
import ApprovalCard from "./ApprovalCard";
import Chip from "./Chip";
import { ApprovalStage, ExtractStage, OutcomeSummary, ValidateStage } from "./Stages";

/** Why the last action on this run failed (a decision the server refused, say). */
export type Notice = { runId: string; text: string };

type Props = {
  view: RunView;
  notice: Notice | null;
  /** Set when the latest refresh failed; the view shown is then the last good answer. */
  error: string | null;
  onDecide: (approved: boolean, note: string) => Promise<void>;
};

/**
 * The selected run. First where it stands (the outcome, or the approval card
 * while it waits on a person), then the three stages that led there.
 */
export default function RunDetail({ view, notice, error, onDecide }: Props) {
  const invoice = view.invoice;
  const extract = stageState(view, "extract");
  const validate = stageState(view, "validate");
  const approval = stageState(view, "approval");

  return (
    <article className="mx-auto max-w-5xl space-y-6 p-6 lg:p-8">
      <header className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-2xl font-semibold tracking-tight">{invoice?.invoice_number ?? view.file}</h2>
          <Chip result={view.result} node={view.node} />
        </div>
        {invoice && (
          <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <span className="text-neutral-800">{invoice.vendor ?? "Vendor not stated"}</span>
            <span className="text-lg font-semibold tabular-nums">
              {money(invoice.total, invoice.currency)}
              {invoice.currency && <span className="ml-1 text-sm font-normal text-neutral-500">{invoice.currency}</span>}
            </span>
          </p>
        )}
        <p className="text-xs text-neutral-500">
          {view.file} · started {dateTime(view.created_at)}
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900">
          {error} Showing the last answer received.
        </p>
      )}

      {notice && (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900">
          {notice.text}
        </p>
      )}

      {view.status === "waiting" && view.card ? (
        <ApprovalCard card={view.card} onDecide={onDecide} />
      ) : (
        // Always has something to say: what is running now, or how the run ended.
        <section aria-label="Outcome" className="space-y-3 rounded-lg border border-neutral-200 bg-white px-5 py-4">
          <OutcomeSummary view={view} />
        </section>
      )}

      <Stage number={1} title="Extract" state={extract} node={view.node}>
        <ExtractStage view={view} active={extract === "active"} />
      </Stage>
      <Stage number={2} title="Validate" state={validate} node={view.node}>
        <ValidateStage view={view} active={validate === "active"} />
      </Stage>
      <Stage number={3} title="Approval" state={approval} node={view.node}>
        <ApprovalStage view={view} active={approval === "active"} />
      </Stage>

      <TechnicalDetails view={view} />
    </article>
  );
}

type StageProps = {
  number: number;
  title: string;
  state: StageState;
  node: string | null;
  children: ReactNode;
};

/** One stage's frame. A stage the run has not reached is a muted header and nothing else. */
function Stage({ number, title, state, node, children }: StageProps) {
  const muted = state === "pending" || state === "skipped";
  const id = `stage-${number}`;
  return (
    <section
      aria-labelledby={id}
      className={`rounded-lg border bg-white ${muted ? "border-dashed border-neutral-300 bg-white/60" : "border-neutral-200"}`}
    >
      <div className={`flex flex-wrap items-baseline justify-between gap-2 px-5 py-3 ${muted ? "" : "border-b border-neutral-100"}`}>
        <h3 id={id} className={`font-semibold ${muted ? "text-neutral-400" : "text-neutral-900"}`}>
          <span className="mr-2 tabular-nums text-neutral-400">{number}</span>
          {title}
        </h3>
        {state === "pending" && <span className="text-sm text-neutral-400">Not yet</span>}
        {state === "skipped" && <span className="text-sm text-neutral-400">Not reached</span>}
        {state === "active" && (
          <span className="text-sm font-medium text-accent">In progress{node ? `: ${nodeLabel(node)}` : ""}</span>
        )}
      </div>
      {!muted && <div className="space-y-5 px-5 py-4">{children}</div>}
    </section>
  );
}

/** Closed until asked for: the model, and one row per step with its time and tokens. */
function TechnicalDetails({ view }: { view: RunView }) {
  const entries = view.timeline;
  const totalMs = entries.reduce((sum, entry) => sum + entry.ms, 0);
  const totalIn = entries.reduce((sum, entry) => sum + entry.tokens_in, 0);
  const totalOut = entries.reduce((sum, entry) => sum + entry.tokens_out, 0);
  const number = (value: number) => value.toLocaleString("en-US");

  return (
    <details>
      <summary className="cursor-pointer text-sm text-neutral-600">Technical details</summary>
      <p className="mt-3 text-xs text-neutral-500">Model: {view.model}</p>
      {entries.length === 0 ? (
        <p className="mt-2 text-sm text-neutral-500">Nothing has run yet.</p>
      ) : (
        <div className="mt-2 overflow-x-auto rounded-md border border-neutral-200 bg-white">
          <table className="w-full text-xs tabular-nums">
            <thead className="bg-neutral-50 text-left text-neutral-500">
              <tr>
                <th className="px-3 py-1.5 font-medium">Step</th>
                <th className="px-3 py-1.5 text-right font-medium">Attempt</th>
                <th className="px-3 py-1.5 text-right font-medium">ms</th>
                <th className="px-3 py-1.5 text-right font-medium">Tokens in</th>
                <th className="px-3 py-1.5 text-right font-medium">Tokens out</th>
                <th className="px-3 py-1.5 font-medium">Result</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry, index) => (
                <tr key={index} className="border-t border-neutral-100">
                  <td className="px-3 py-1.5 font-mono whitespace-nowrap">{entry.node}</td>
                  <td className="px-3 py-1.5 text-right">{entry.attempt}</td>
                  <td className="px-3 py-1.5 text-right">{number(entry.ms)}</td>
                  <td className="px-3 py-1.5 text-right">{entry.kind === "model" ? number(entry.tokens_in) : "—"}</td>
                  <td className="px-3 py-1.5 text-right">{entry.kind === "model" ? number(entry.tokens_out) : "—"}</td>
                  <td className="px-3 py-1.5 text-neutral-600">{entry.summary}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-neutral-200 font-medium">
                <td className="px-3 py-1.5">Total</td>
                <td />
                <td className="px-3 py-1.5 text-right">{number(totalMs)}</td>
                <td className="px-3 py-1.5 text-right">{number(totalIn)}</td>
                <td className="px-3 py-1.5 text-right">{number(totalOut)}</td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </details>
  );
}
