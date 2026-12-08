import { useState, type FormEvent } from "react";
import { api, messageOf } from "@/lib/api";

const ACCEPTED = ".txt,.pdf,.json,.csv,.xml";

type Props = {
  samples: string[];
  /** Starts a run with the given request and selects it. Throws if the request fails. */
  onStart: (begin: () => Promise<{ run_id: string }>) => Promise<void>;
};

/** The two ways to start a run: pick a sample, or upload a file. */
export default function StartRun({ samples, onStart }: Props) {
  const [sample, setSample] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const chosen = sample || samples[0] || "";

  async function begin(request: () => Promise<{ run_id: string }>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await onStart(request);
      return true;
    } catch (failure) {
      setError(messageOf(failure));
      return false;
    } finally {
      setBusy(false);
    }
  }

  function runSample(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (chosen) void begin(() => api.startSample(chosen));
  }

  async function runUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget; // read before awaiting: React clears it afterwards
    if (!file) return;
    if (await begin(() => api.upload(file))) {
      form.reset();
      setFile(null);
    }
  }

  return (
    <div className="space-y-5">
      <form onSubmit={runSample}>
        <label htmlFor="sample" className="block text-sm font-medium text-neutral-800">
          Run a sample
        </label>
        <div className="mt-1.5 flex gap-2">
          <select
            id="sample"
            className="field min-w-0 flex-1"
            value={chosen}
            onChange={(event) => setSample(event.target.value)}
            disabled={samples.length === 0}
          >
            {samples.length === 0 && <option value="">No samples available</option>}
            {samples.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
          <button type="submit" className="btn btn-primary" disabled={busy || !chosen}>
            Run
          </button>
        </div>
      </form>

      <form onSubmit={runUpload}>
        <label htmlFor="upload" className="block text-sm font-medium text-neutral-800">
          Upload invoice
        </label>
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <input
            id="upload"
            type="file"
            accept={ACCEPTED}
            aria-describedby="upload-help"
            className="min-w-0 flex-1 text-sm text-neutral-700 file:mr-3 file:rounded-md file:border file:border-neutral-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-neutral-800 hover:file:bg-neutral-50"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
          <button type="submit" className="btn btn-secondary" disabled={busy || !file}>
            Upload and run
          </button>
        </div>
        <p id="upload-help" className="mt-1 text-xs text-neutral-500">
          .txt, .pdf, .json, .csv or .xml, up to 2 MB.
        </p>
      </form>

      {error && (
        <p role="alert" className="text-sm text-red-800">
          {error}
        </p>
      )}
    </div>
  );
}
