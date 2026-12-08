import { useState } from "react";
import type { ApprovalCard as Card } from "@/lib/api";
import { RECOMMENDATIONS, VERDICTS } from "@/lib/format";
import Findings from "./Findings";

type Props = {
  card: Card;
  /** Sends the decision; the parent shows the result or the server's message. */
  onDecide: (approved: boolean, note: string) => Promise<void>;
};

/** Shown at the top of a run that is waiting on a person, under the header that names the invoice. */
export default function ApprovalCard({ card, onDecide }: Props) {
  const [note, setNote] = useState("");
  const [sending, setSending] = useState<"approve" | "reject" | null>(null);

  async function send(approved: boolean) {
    setSending(approved ? "approve" : "reject");
    try {
      await onDecide(approved, note);
    } finally {
      setSending(null);
    }
  }

  const { recommendation, review } = card;

  return (
    <section aria-labelledby="approval-heading" className="space-y-5 rounded-lg border-2 border-accent bg-white p-5">
      <h3 id="approval-heading" className="text-lg font-semibold">
        Needs your decision
      </h3>

      <div>
        <h4 className="mb-2 text-sm font-semibold text-neutral-700">Why it needs a person</h4>
        <Findings findings={card.reasons} empty="No reasons were given." />
      </div>

      {recommendation && (
        <div className="text-sm">
          <h4 className="mb-1 font-semibold text-neutral-700">The approver</h4>
          <p className="font-medium">{RECOMMENDATIONS[recommendation.recommendation]}</p>
          <p className="mt-1 text-neutral-700">{recommendation.reasoning}</p>
          {recommendation.concerns.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-neutral-700">
              {recommendation.concerns.map((concern, index) => (
                <li key={index}>{concern}</li>
              ))}
            </ul>
          )}
          {review && (
            <p className="mt-2 text-neutral-600">
              The critic {VERDICTS[review.verdict].toLowerCase()}
              {review.objections.length > 0 ? `: ${review.objections.join(" ")}` : "."}
            </p>
          )}
        </div>
      )}

      <div>
        <label htmlFor="decision-note" className="block text-sm font-medium text-neutral-800">
          Note <span className="font-normal text-neutral-500">(optional, kept with the decision)</span>
        </label>
        <textarea
          id="decision-note"
          rows={2}
          className="field mt-1.5 w-full"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          disabled={sending !== null}
        />
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="btn btn-primary" onClick={() => send(true)} disabled={sending !== null}>
          {sending === "approve" ? "Approving…" : "Approve"}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => send(false)} disabled={sending !== null}>
          {sending === "reject" ? "Rejecting…" : "Reject"}
        </button>
        <span className="text-xs text-neutral-500">Approving pays the invoice.</span>
      </div>
    </section>
  );
}
