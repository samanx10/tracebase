import { apiDownload } from "@/lib/api";

/** The agent's cases as JSONL (the import format), for "Export". */
export async function GET(_request: Request, context: RouteContext<"/api/cases/[agentId]">) {
  const { agentId } = await context.params;
  if (!/^agt_[0-9a-f]{12}$/.test(agentId)) return new Response(null, { status: 404 });
  return apiDownload(`/agents/${agentId}/cases/export.jsonl`);
}
