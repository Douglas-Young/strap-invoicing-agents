import { useState } from "react";
import { messageOf, type RunSummary } from "@/lib/api";
import { money } from "@/lib/format";
import Chip from "./Chip";

type Props = {
  runs: RunSummary[] | null;
  /** The inbox could not be fetched (the error itself is shown above the list). */
  unavailable: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onReset: () => Promise<void>;
};

/** The inbox: every run, newest first (the API's order). */
export default function RunList({ runs, unavailable, selectedId, onSelect, onReset }: Props) {
  return (
    <section aria-labelledby="runs-heading">
      <div className="flex items-start justify-between gap-3">
        <h2 id="runs-heading" className="text-sm font-semibold text-neutral-700">
          Runs
        </h2>
        <ResetControl onReset={onReset} />
      </div>

      {runs === null ? (
        <p className="mt-2 text-sm text-neutral-500">{unavailable ? "Not available right now." : "Loading…"}</p>
      ) : runs.length === 0 ? (
        <p className="mt-2 text-sm text-neutral-500">No runs yet.</p>
      ) : (
        <ul className="mt-2 divide-y divide-neutral-100 rounded-md border border-neutral-200">
          {runs.map((run) => {
            const selected = run.run_id === selectedId;
            const known = run.vendor !== null || run.total !== null;
            return (
              <li key={run.run_id}>
                <button
                  type="button"
                  onClick={() => onSelect(run.run_id)}
                  aria-current={selected ? "true" : undefined}
                  className={`block w-full px-3 py-2.5 text-left ${
                    selected ? "bg-accent-soft shadow-[inset_3px_0_0_var(--color-accent)]" : "hover:bg-neutral-50"
                  }`}
                >
                  <span className="flex items-start justify-between gap-3">
                    <span className="truncate text-sm font-medium">{run.file ?? run.run_id}</span>
                    <Chip result={run.result} node={run.node} />
                  </span>
                  {known && (
                    <span className="mt-0.5 flex justify-between gap-3 text-sm text-neutral-600">
                      <span className="truncate">{run.vendor ?? "Vendor unknown"}</span>
                      <span className="whitespace-nowrap tabular-nums">{money(run.total, run.currency)}</span>
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** "Reset" asks for a second click before it clears everything. */
function ResetControl({ onReset }: { onReset: () => Promise<void> }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    try {
      await onReset();
      setConfirming(false);
      setError(null);
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1 text-right text-xs">
      {confirming ? (
        <span className="flex flex-wrap items-center justify-end gap-2">
          <span className="text-neutral-700">Clear every run and processed invoice?</span>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 font-semibold text-red-800 hover:bg-red-50"
            onClick={confirm}
            disabled={busy}
          >
            {busy ? "Resetting…" : "Yes, reset"}
          </button>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-neutral-700 hover:bg-neutral-100"
            onClick={() => setConfirming(false)}
            disabled={busy}
            autoFocus
          >
            Cancel
          </button>
        </span>
      ) : (
        <button
          type="button"
          className="rounded px-1.5 py-0.5 text-neutral-600 hover:bg-neutral-100 hover:text-neutral-900"
          onClick={() => {
            setError(null);
            setConfirming(true);
          }}
        >
          Reset
        </button>
      )}
      {error && (
        <span role="alert" className="text-red-800">
          {error}
        </span>
      )}
    </div>
  );
}
