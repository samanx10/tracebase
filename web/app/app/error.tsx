"use client";

import { TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

/**
 * Errors inside /app render here, inside the shell (sidebar and page bar stay), so a
 * failing page never drops someone out of the app. `retry` refetches the segment.
 */
export default function AppError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  const digest = error instanceof Error && "digest" in error ? String(error.digest ?? "") : "";

  return (
    <div role="alert" className="mx-auto flex max-w-lg flex-col items-start py-16">
      <TriangleAlert aria-hidden="true" className="size-5 text-warn" />
      <h1 className="mt-4 text-xl leading-[1.15] font-normal tracking-[-0.035em] text-fg">This page couldn&apos;t load</h1>
      <p className="mt-2 text-sm text-muted">
        Something went wrong on our side while loading it. Your agents, runs and settings are safe. Trying again
        usually works; if it keeps happening, the API may be down.
      </p>
      {digest ? (
        <p className="mt-4 text-xs text-dim">
          Reference: <code className="font-mono text-muted">{digest}</code>
        </p>
      ) : null}
      <div className="mt-8 flex flex-wrap items-center gap-2">
        <Button variant="primary" onClick={() => retry()}>
          Try again
        </Button>
        <Button variant="ghost" asChild>
          <Link href="/app">Back to Overview</Link>
        </Button>
      </div>
    </div>
  );
}
