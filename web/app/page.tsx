import { Suspense } from "react";
import StrapApp from "@/components/StrapApp";

// The whole page is one client component that reads ?run=<id> from the URL.
// Reading the URL in a client component needs a Suspense boundary, so the
// static shell shows the fallback until the browser takes over.
export default function Page() {
  return (
    <Suspense fallback={<p className="p-8 text-neutral-600">Loading…</p>}>
      <StrapApp />
    </Suspense>
  );
}
