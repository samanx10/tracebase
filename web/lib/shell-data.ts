import "server-only";

import { cache } from "react";

import { apiGet } from "@/lib/api";
import type { ConduitConnection } from "@/lib/conduit";
import type { Agent } from "@/lib/runs";

/**
 * Data the app shell shows on every page (sidebar, page bar, palette), fetched once per
 * request however many shell parts ask for it.
 */
export const shellAgents = cache(async (): Promise<Agent[]> => {
  const result = await apiGet<{ agents: Agent[] }>("/agents");
  return result.ok ? result.data.agents : [];
});

export const shellConduit = cache(async (): Promise<ConduitConnection | null> => {
  const result = await apiGet<ConduitConnection>("/settings/conduit");
  return result.ok ? result.data : null;
});
