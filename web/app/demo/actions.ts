"use server";

import { revalidatePath } from "next/cache";

import { apiPost } from "@/lib/api";
import { demoLanding } from "@/lib/demo";
import type { Agent } from "@/lib/runs";
import { requireActionUser } from "@/lib/session";

export type DemoState = { error: string } | { href: string };

/** After the anonymous sign-in: the sample agent (created once), and where to go next. */
export async function startDemo(): Promise<DemoState> {
  const caller = await requireActionUser("/demo");
  if ("error" in caller) return { error: caller.error };
  // A signed-in person who follows a demo link keeps their own workspace.
  if (!caller.isDemo) return { href: "/app" };
  const result = await apiPost<Agent>("/agents/sample");
  if (!result.ok) {
    return { error: `Couldn't load the sample agent (${result.error}). Try again in a moment.` };
  }
  revalidatePath("/app", "layout");
  return { href: demoLanding(result.data.id) };
}
