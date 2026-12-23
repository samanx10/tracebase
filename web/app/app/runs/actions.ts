"use server";

import { apiGet } from "@/lib/api";
import { apiQuery, parseFilters } from "@/lib/run-filters";
import type { RunsPage } from "@/lib/runs";
import { requireActionUser } from "@/lib/session";

/** The next page of /app/runs, for Load more. */
export async function loadMoreRuns(
  params: Record<string, string>,
  before: string,
): Promise<{ ok: true; page: RunsPage } | { ok: false; error: string }> {
  const caller = await requireActionUser("/app/runs");
  if ("error" in caller) return { ok: false, error: caller.error };
  if (!/^[A-Za-z0-9_-]{1,200}$/.test(before)) return { ok: false, error: "Start again from the first page." };
  const result = await apiGet<RunsPage>(apiQuery(parseFilters(params), before));
  return result.ok ? { ok: true, page: result.data } : { ok: false, error: result.error };
}
