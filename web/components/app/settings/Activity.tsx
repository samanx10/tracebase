import { formatTimestamp } from "@/lib/format";
import { actorLabel, describeEvent, type SettingsEvent } from "@/lib/settings-events";

function sentenceStart(label: string): string {
  return label.charAt(0).toUpperCase() + label.slice(1);
}

/** The latest settings changes, newest first (admins only; the API keeps them forever). */
export function Activity({ events, people }: { events: SettingsEvent[]; people: Record<string, string> }) {
  if (!events.length) {
    return <p className="text-13 text-muted">No settings changes yet. Key, spend, Conduit, release and token changes show here.</p>;
  }
  return (
    <ol className="divide-y divide-line rounded-md border border-line-strong">
      {events.map((event) => (
        <li key={event.id} className="flex flex-col gap-0.5 px-4 py-3 sm:flex-row sm:items-baseline sm:gap-4">
          <p className="min-w-0 flex-1 text-13 text-fg wrap-anywhere">
            <span className="font-medium">{sentenceStart(actorLabel(event, people))}</span>{" "}
            <span className="text-muted">{describeEvent(event)}</span>
          </p>
          <time dateTime={event.created_at} className="shrink-0 font-mono text-xs text-dim tabular-nums">
            {formatTimestamp(event.created_at)}
          </time>
        </li>
      ))}
    </ol>
  );
}
