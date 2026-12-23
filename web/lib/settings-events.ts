/**
 * The settings audit log (GET /settings/events, admins only) in words. Unknown actions
 * from a newer API still show, by their raw name.
 */

export type SettingsEvent = {
  id: number;
  actor: string;
  actor_role: string;
  action: string;
  target: string | null;
  detail: Record<string, unknown> | null;
  created_at: string;
};

export type SettingsEventsResponse = { events: SettingsEvent[]; next_before: number | null };

const PROVIDER: Record<string, string> = { anthropic: "Anthropic", openai: "OpenAI", gemini: "Gemini" };

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function change(detail: Record<string, unknown> | null, key: string): { from: unknown; to: unknown } | null {
  const value = detail?.[key];
  return value && typeof value === "object" && "to" in value ? (value as { from: unknown; to: unknown }) : null;
}

function usd(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? `$${Number(value).toFixed(2)}` : "no cap";
}

/** One line for an event, without the actor ("changed the spend cap to $5.00"). */
export function describeEvent(event: Pick<SettingsEvent, "action" | "target" | "detail">): string {
  const { action, target, detail } = event;
  const provider = (target && PROVIDER[target]) ?? target ?? "a provider";
  const scope = text(detail?.scope) === "personal" ? "their own" : "the workspace";
  switch (action) {
    case "model_key.set": {
      const last4 = text(detail?.last4);
      return `saved ${scope} ${provider} key${last4 ? ` ending ${last4}` : ""}`;
    }
    case "model_key.delete":
      return `removed ${scope} ${provider} key`;
    case "spend_cap.set": {
      const cap = change(detail, "daily_spend_cap_usd");
      return cap ? `changed the daily spend cap from ${usd(cap.from)} to ${usd(cap.to)}` : "changed the daily spend cap";
    }
    case "conduit.set":
      return `connected Conduit at ${text(detail?.url) ?? target ?? "a new address"}`;
    case "conduit.delete":
      return "disconnected Conduit";
    case "release_access.set": {
      const allowed = change(detail, "members_may_promote")?.to;
      return allowed ? "let members promote and roll back" : "limited promote and roll back to admins";
    }
    case "api_token.create": {
      const scopes = Array.isArray(detail?.scopes) ? ` (${(detail.scopes as string[]).join(", ")})` : "";
      return `created API token “${text(detail?.name) ?? target}”${scopes}`;
    }
    case "api_token.revoke":
      return `revoked API token “${text(detail?.name) ?? target}”`;
    case "webhook.create":
      return `added a webhook to ${text(detail?.host) ?? "a URL"}`;
    case "webhook.update":
      return "changed a webhook";
    case "webhook.rotate":
      return "rotated a webhook's signing secret";
    case "webhook.delete":
      return `removed the webhook to ${text(detail?.host) ?? "a URL"}`;
    case "runtime.set":
      return "changed the runtime settings (eval concurrency, queue cap, run retention)";
    default:
      return action;
  }
}

/** Who did it: a person's name from the members list, or the API token. */
export function actorLabel(event: Pick<SettingsEvent, "actor" | "actor_role">, people: Record<string, string>): string {
  if (event.actor.startsWith("apitoken:")) return `API token ${event.actor.slice("apitoken:".length, "apitoken:".length + 6)}`;
  return people[event.actor] ?? "A former member";
}
