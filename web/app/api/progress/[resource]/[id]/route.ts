import { apiEvents } from "@/lib/api";

export async function GET(request: Request, context: RouteContext<"/api/progress/[resource]/[id]">) {
  const { resource, id } = await context.params;
  const valid =
    (resource === "runs" && /^run_[0-9a-f]{12}$/.test(id)) ||
    (resource === "evals" && /^evr_[0-9a-f]{12}$/.test(id));
  if (!valid) return new Response(null, { status: 404 });
  return apiEvents(`/${resource}/${id}/events`, request.signal);
}
