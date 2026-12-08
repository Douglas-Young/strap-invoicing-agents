import type { Finding } from "@/lib/api";

/**
 * A list of findings. Blocking ones (the invoice is rejected) and flags (a person
 * should look) differ in word, shape and color: a solid "Blocking" tag versus an
 * outlined "Flag" tag.
 */
export default function Findings({ findings, empty }: { findings: Finding[]; empty?: string }) {
  if (findings.length === 0) {
    return empty ? <p className="text-sm text-neutral-600">{empty}</p> : null;
  }
  return (
    <ul className="space-y-2">
      {findings.map((finding, index) => (
        <li key={index} className="flex items-baseline gap-2 text-sm">
          <FindingTag blocking={finding.blocking} />
          <span className="min-w-0 flex-1">{finding.message}</span>
        </li>
      ))}
    </ul>
  );
}

export function FindingTag({ blocking }: { blocking: boolean }) {
  return blocking ? (
    <span className="shrink-0 rounded bg-red-700 px-1.5 py-0.5 text-xs font-semibold text-white">Blocking</span>
  ) : (
    <span className="shrink-0 rounded border border-amber-500 bg-amber-50 px-1.5 py-px text-xs font-semibold text-amber-900">
      Flag
    </span>
  );
}
