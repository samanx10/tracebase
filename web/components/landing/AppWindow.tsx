import type { CSSProperties, ReactNode } from "react";

import { AppIcon } from "@/components/landing/AppIcon";
import { TraceWaterfall } from "@/components/landing/TraceWaterfall";
import { VerdictChip } from "@/components/ui/VerdictChip";
import { formatCount, formatDuration, formatPercentChange, formatUsd } from "@/lib/format";
import { costPerRun, sampleVerdict } from "@/lib/sample-gate";
import { flaggedSpan, rootSpan, sampleTrace } from "@/lib/sample-trace";

const costChangePct = ((costPerRun.v7 - costPerRun.v6) / costPerRun.v6) * 100;

const summary =
  `Illustration of the Tracebase app showing a sample run. Run ${sampleTrace.runId} of the ${sampleTrace.agent}, ` +
  `version ${sampleTrace.version}: ${sampleTrace.spans.length} spans, ${formatDuration(rootSpan.durationMs)}, ` +
  `${formatCount(rootSpan.tokens ?? 0)} tokens, ${formatUsd(rootSpan.costUsd ?? 0)}. ` +
  `The span ${flaggedSpan.name} is flagged by the ${flaggedSpan.scorer} scorer. ` +
  `Gate verdict ${sampleVerdict.status}: ${sampleVerdict.casesPassed} of ${sampleVerdict.casesTotal} cases passed. ` +
  `Reasons: ${sampleVerdict.reasons.map((reason) => reason.title.toLowerCase()).join("; ")}.`;

/**
 * The hero visual: the product drawn in code, cut down to the two things
 * that matter on a first read: a run's trace waterfall and the gate verdict
 * that blocks the version. The full shell (sidebar, span detail) lives in
 * the demo. Everything inside is sample data from lib/.
 */
export function AppWindow() {
  return (
    <figure
      className="window animate-rise overflow-hidden rounded-lg sm:rounded-xl"
      style={{ "--d": "260ms" } as CSSProperties}
    >
      <figcaption className="sr-only">{summary}</figcaption>
      <div aria-hidden="true" className="min-w-0">
        <TopBar />
        <RunStats />
        <div className="grid lg:grid-cols-[minmax(0,1fr)_19rem]">
          <div className="min-w-0">
            <TraceWaterfall />
          </div>
          <GatePanel />
        </div>
      </div>
    </figure>
  );
}


function TopBar() {
  return (
    <div className="flex h-12 items-center gap-3 border-b border-line px-3 sm:px-5">
      <span className="flex min-w-0 items-center gap-2 text-xs">
        <span className="hidden text-muted sm:inline">Runs</span>
        <span className="hidden text-line-strong sm:inline">/</span>
        <span className="truncate font-mono text-fg">{sampleTrace.runId}</span>
      </span>
      <Tag>{sampleTrace.agentSlug}</Tag>
      <Tag>{sampleTrace.version}</Tag>
      <span className="hidden md:inline-flex">
        <Tag>replay of {sampleTrace.caseId}</Tag>
      </span>
      <span className="ml-auto flex items-center gap-2.5">
        <span className="text-2xs text-dim">Sample run</span>
        <span className="hidden h-7 items-center rounded-sm border border-line bg-raised px-2.5 text-2xs font-medium text-fg sm:inline-flex">
          Save as case
        </span>
      </span>
    </div>
  );
}

function Tag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex h-5 shrink-0 items-center rounded-xs border border-line px-1.5 font-mono text-2xs text-muted">
      {children}
    </span>
  );
}

function RunStats() {
  const stats = [
    { label: "Duration", value: formatDuration(rootSpan.durationMs) },
    { label: "Spans", value: String(sampleTrace.spans.length), wide: true },
    { label: "Tokens", value: formatCount(rootSpan.tokens ?? 0) },
    { label: "Cost", value: formatUsd(rootSpan.costUsd ?? 0) },
    {
      label: `Cost vs ${sampleVerdict.baseline}`,
      value: formatPercentChange(costChangePct),
      note: "limit +15%",
      wide: true,
    },
  ];
  return (
    <dl className="grid grid-cols-3 divide-x divide-line border-b border-line sm:grid-cols-5">
      {stats.map((stat) => (
        <div key={stat.label} className={`px-3 py-3 sm:px-5 ${stat.wide ? "hidden sm:block" : ""}`}>
          <dt className="text-2xs text-dim">{stat.label}</dt>
          <dd className="mt-1 flex items-baseline gap-2 font-mono text-sm text-fg">
            {stat.value}
            {stat.note ? <span className="text-2xs text-dim">{stat.note}</span> : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}


function GatePanel() {
  const { status, candidate, baseline, casesPassed, casesTotal, trials, reasons } = sampleVerdict;
  return (
    <div className="flex flex-col border-t border-line bg-bg/40 lg:border-t-0 lg:border-l">
      <div className="flex h-12 items-center justify-between border-b border-line px-4 sm:px-5 lg:h-8">
        <span className="flex items-center gap-2 text-2xs text-dim">
          <AppIcon name="gates" className="size-3" />
          Gate
          <span className="font-mono text-muted">
            {candidate} vs {baseline}
          </span>
        </span>
        <span className="lg:hidden">
          <VerdictChip status={status} />
        </span>
      </div>

      <div className="px-4 pt-5 sm:px-5">
        <div className="hidden items-center justify-between lg:flex">
          <p className="text-lg font-medium tracking-[-0.03em] text-fg">Version blocked</p>
          <VerdictChip status={status} size="lg" />
        </div>
        <p className="text-xs text-muted lg:mt-4">
          <span className="font-mono text-fg">
            {casesPassed}/{casesTotal}
          </span>{" "}
          cases passed, <span className="font-mono text-fg">{trials}</span> trials each
        </p>
        <div className="mt-2.5 flex gap-[3px]">
          {Array.from({ length: casesTotal }, (_, i) => (
            <span key={i} className={`h-1.5 flex-1 rounded-[1px] ${i === 16 ? "bg-fail" : "bg-pass/45"}`} />
          ))}
        </div>
      </div>

      <ol className="mt-5 flex flex-col border-t border-line">
        {reasons.map((reason, index) => (
          <li key={reason.title} className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-2 border-b border-line px-4 py-3.5 sm:px-5">
            <span className="font-mono text-xs leading-5 text-dim">{index + 1}</span>
            <div>
              <p className="text-xs leading-5 font-medium text-fg">{reason.title}</p>
              <p className="mt-0.5 text-xs leading-5 text-muted">
                {reason.detail.map((part, i) =>
                  typeof part === "string" ? (
                    part
                  ) : (
                    <span key={i} className="font-mono text-fg">
                      {part.value}
                    </span>
                  ),
                )}
              </p>
              {index === 0 ? (
                <dl className="mt-3 hidden grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-2xs lg:grid">
                  {reason.evidence.map((row) => (
                    <div key={row.label} className="col-span-2 grid grid-cols-subgrid">
                      <dt className="text-dim">{row.label}</dt>
                      <dd className="text-right font-mono text-muted">{row.value}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
            </div>
          </li>
        ))}
      </ol>

      <div className="mt-auto flex items-center justify-between gap-3 px-4 py-4 sm:px-5">
        <span className="font-mono text-2xs text-muted">
          live <span className="text-dim">→</span> <span className="text-fg">{baseline}</span>
        </span>
        <span className="flex items-center gap-2">
          <span className="inline-flex h-7 items-center rounded-sm border border-line px-2.5 text-2xs text-dim">
            Promote {candidate}
          </span>
          <span className="inline-flex h-7 items-center rounded-sm border border-line bg-raised px-2.5 text-2xs font-medium text-fg">
            Open eval run
          </span>
        </span>
      </div>
    </div>
  );
}

