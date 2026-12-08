"use client";

// The page: the inbox on the left, the selected run on the right.
//
// The page keeps no copy of a run's progress. It shows what the API last
// returned, and polls while something is moving. The selected run lives in the
// URL (?run=<id>), so a refresh mid-run shows the same run as it stands now.

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, ApiError, isActive, messageOf, type RunSummary, type RunView } from "@/lib/api";
import RunDetail, { type Notice } from "./RunDetail";
import RunList from "./RunList";
import StartRun from "./StartRun";

const POLL_MS = 1000;
const RETRY_MS = 5000; // after an error, try again a little more slowly

/**
 * Run `step` now, then again after the delay it returns (null stops the loop).
 * `alive()` turns false once the loop is stopped, so a late answer is dropped.
 * Returns the stop function, ready to be an effect's cleanup.
 */
function poll(step: (alive: () => boolean) => Promise<number | null>): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const alive = () => !stopped;
  const tick = async () => {
    const delay = await step(alive);
    if (!stopped && delay !== null) timer = setTimeout(tick, delay);
  };
  void tick();
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

/** Change ?run= without a page load. Next.js keeps useSearchParams in step with history changes. */
function selectRun(id: string | null) {
  window.history.pushState(null, "", id ? `?run=${encodeURIComponent(id)}` : window.location.pathname);
}

export default function StrapApp() {
  const selectedId = useSearchParams().get("run");

  const [samples, setSamples] = useState<string[]>([]);
  const [samplesError, setSamplesError] = useState<string | null>(null);

  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [runsVersion, setRunsVersion] = useState(0); // bump to fetch the inbox again after an action

  const [view, setView] = useState<RunView | null>(null);
  const [viewError, setViewError] = useState<{ runId: string; message: string } | null>(null);
  const [viewVersion, setViewVersion] = useState(0); // bump to fetch the selected run again

  const [notice, setNotice] = useState<Notice | null>(null);

  // The sample names: fetched once, retried while the service is unavailable.
  useEffect(
    () =>
      poll(async (alive) => {
        try {
          const names = await api.samples();
          if (alive()) {
            setSamples(names);
            setSamplesError(null);
          }
          return null;
        } catch (error) {
          if (alive()) setSamplesError(messageOf(error));
          return RETRY_MS;
        }
      }),
    [],
  );

  // The inbox: polled every second while any run is queued or running.
  useEffect(
    () =>
      poll(async (alive) => {
        try {
          const rows = await api.runs();
          if (!alive()) return null;
          setRuns(rows);
          setRunsError(null);
          return rows.some((row) => isActive(row.status)) ? POLL_MS : null;
        } catch (error) {
          if (alive()) setRunsError(messageOf(error));
          return RETRY_MS;
        }
      }),
    [runsVersion],
  );

  // The selected run: polled every second while it is queued or running.
  useEffect(() => {
    if (!selectedId) return;
    return poll(async (alive) => {
      try {
        const run = await api.run(selectedId);
        if (!alive()) return null;
        setView(run);
        setViewError(null);
        return isActive(run.status) ? POLL_MS : null;
      } catch (error) {
        if (!alive()) return null;
        const missing = error instanceof ApiError && error.status === 404;
        const message = missing ? "This run does not exist. It may have been cleared by a reset." : messageOf(error);
        setViewError({ runId: selectedId, message });
        return missing ? null : RETRY_MS;
      }
    });
  }, [selectedId, viewVersion]);

  // Only show what belongs to the run in the URL (the last answer may be for another one).
  const shownView = view && view.run_id === selectedId ? view : null;
  const shownViewError = viewError && viewError.runId === selectedId ? viewError.message : null;
  const serviceError = runsError ?? samplesError;

  async function start(begin: () => Promise<{ run_id: string }>) {
    const { run_id } = await begin(); // an error is shown by StartRun
    selectRun(run_id);
    setRunsVersion((v) => v + 1);
  }

  async function decide(runId: string, approved: boolean, note: string) {
    try {
      setView(await api.decide(runId, approved, note)); // the outcome now shows at the top of the run
      setNotice(null);
    } catch (error) {
      setNotice({ runId, text: messageOf(error) });
      // 409: the run was not waiting after all. Fetch it again to show where it really stands.
      if (error instanceof ApiError && error.status === 409) setViewVersion((v) => v + 1);
    }
    setRunsVersion((v) => v + 1);
  }

  async function reset() {
    await api.reset(); // an error (409 while a run is in progress) is shown by RunList
    selectRun(null);
    setNotice(null);
    setRunsVersion((v) => v + 1);
  }

  return (
    <main className="lg:grid lg:h-screen lg:grid-cols-[minmax(20rem,26rem)_1fr]">
      <section
        aria-label="Inbox"
        className="space-y-6 border-b border-neutral-200 bg-white p-6 lg:overflow-y-auto lg:border-r lg:border-b-0"
      >
        <header>
          <h1 className="text-xl font-semibold tracking-tight">Strap</h1>
          <p className="text-sm text-neutral-600">Invoice processing</p>
        </header>

        {serviceError && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900">
            {serviceError} <span className="text-red-800/80">Trying again every few seconds.</span>
          </p>
        )}

        <StartRun samples={samples} onStart={start} />
        <RunList
          runs={runs}
          unavailable={runsError !== null}
          selectedId={selectedId}
          onSelect={selectRun}
          onReset={reset}
        />
      </section>

      <section aria-label="Selected run" className="min-w-0 lg:overflow-y-auto">
        {!selectedId ? (
          <p className="flex h-full items-center justify-center p-8 text-center text-neutral-500">
            Run a sample or upload an invoice to see it processed here, or pick a run from the list.
          </p>
        ) : shownView ? (
          <RunDetail
            view={shownView}
            notice={notice && notice.runId === shownView.run_id ? notice : null}
            error={shownViewError}
            onDecide={(approved, note) => decide(shownView.run_id, approved, note)}
          />
        ) : shownViewError ? (
          <p role="alert" className="m-8 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-900">
            {shownViewError}
          </p>
        ) : (
          <p className="p-8 text-neutral-600">Loading the run…</p>
        )}
      </section>
    </main>
  );
}
