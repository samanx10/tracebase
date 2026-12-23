"use client";

import { useState, useTransition } from "react";

import { loadMoreRuns } from "@/app/app/runs/actions";
import { RunsTable } from "@/components/app/RunsTable";
import { Button } from "@/components/ui/button";
import type { RunSummary } from "@/lib/runs";

/** Appends older runs below the first page, one page per click. */
export function LoadMoreRuns({ params, cursor }: { params: Record<string, string>; cursor: string | null }) {
  const [pages, setPages] = useState<RunSummary[][]>([]);
  const [next, setNext] = useState(cursor);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  return (
    <>
      {pages.map((runs, i) => (
        <RunsTable key={i} runs={runs} />
      ))}
      <div className="flex flex-wrap items-center gap-3 py-4">
        {next ? (
          <Button
            type="button"
            disabled={pending}
            onClick={() =>
              start(async () => {
                const result = await loadMoreRuns(params, next);
                if (!result.ok) {
                  setError(result.error);
                  return;
                }
                setError(null);
                setPages((p) => [...p, result.page.runs]);
                setNext(result.page.next_cursor ?? null);
              })
            }
          >
            {pending ? "Loading…" : "Load more"}
          </Button>
        ) : (
          <p className="text-xs text-muted">That&apos;s every run that matches.</p>
        )}
        <p role="alert" className="text-sm text-danger empty:hidden">
          {error}
        </p>
      </div>
    </>
  );
}
