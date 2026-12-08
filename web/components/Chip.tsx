import type { Result } from "@/lib/api";
import { RESULT_LABELS, STAGE_NAMES, stageOf } from "@/lib/format";

// Soft tints with a matching ring; the word on the chip always carries the meaning.
const STYLES: Record<Result, string> = {
  PAID: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  REJECTED: "bg-red-50 text-red-800 ring-red-200",
  WAITING: "bg-amber-50 text-amber-900 ring-amber-300",
  RUNNING: "bg-accent-soft text-accent-strong ring-accent/30",
  QUEUED: "bg-neutral-100 text-neutral-700 ring-neutral-200",
  FAILED: "bg-white text-red-800 ring-red-300",
  UNCONFIRMED: "bg-white text-amber-900 ring-amber-400",
};

/** How a run stands, in one or two words. A running run also names its stage. */
export default function Chip({ result, node }: { result: Result; node?: string | null }) {
  const stage = result === "RUNNING" ? stageOf(node) : null;
  const label = stage ? `Running · ${STAGE_NAMES[stage]}` : RESULT_LABELS[result];
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${STYLES[result]}`}
    >
      {label}
    </span>
  );
}
