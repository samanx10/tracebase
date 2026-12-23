import Link from "next/link";

import { RunStatus, Tag } from "@/components/app/StatusBadge";
import { formatCost, formatCount, formatDuration, formatTimestamp } from "@/lib/format";
import { inputPreview, type RunSummary } from "@/lib/runs";

export function RunsTable({ runs }: { runs: RunSummary[] }) {
  return (
    <ul className="@container divide-y divide-line border-y border-line">
      {runs.map((run) => (
        <li key={run.id}>
          <Link
            href={`/app/runs/${run.id}`}
            className="group grid gap-1.5 py-3 font-mono text-xs text-muted hover:bg-raised focus-visible:outline-2 focus-visible:outline-accent"
          >
            <div className="flex min-w-0 flex-col gap-1 @sm:flex-row @sm:items-center @sm:justify-between @sm:gap-4">
              <span className="line-clamp-2 wrap-anywhere font-sans text-sm text-fg group-hover:text-accent">
                {inputPreview(run.input, 120)}
              </span>
              <RunStatus status={run.status} className="shrink-0 font-sans" />
            </div>
            <div className="flex flex-wrap justify-between gap-x-4 gap-y-1">
              <span className="flex min-w-0 items-center gap-2">
                <span className="truncate">{run.agent_name} v{run.version}</span>
                {run.playground ? <Tag>Try</Tag> : null}
              </span>
              <time dateTime={run.created_at}>{formatTimestamp(run.created_at)}</time>
            </div>
            <div className="flex flex-wrap justify-between gap-x-4 gap-y-1">
              <span>{run.id}</span>
              <span>
                {run.duration_ms === null ? "In progress" : formatDuration(run.duration_ms)} ·{" "}
                {formatCount(run.input_tokens + run.output_tokens)} tokens · {run.cost_usd === null ? "Cost unknown" : formatCost(run.cost_usd)}
              </span>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}
