import type { CSSProperties } from "react";

import { formatCount, formatDuration, formatUsd } from "@/lib/format";
import { sampleTrace, type Span, type SpanKind } from "@/lib/sample-trace";

// Name | timeline | duration, plus tokens and cost from sm up.
const columns =
  "grid grid-cols-[9.5rem_minmax(0,1fr)_3.25rem] items-center gap-x-3 px-3 sm:grid-cols-[12rem_minmax(0,1fr)_3.5rem_3rem_4.25rem] sm:gap-x-4 sm:px-5";

const barTone: Record<SpanKind, string> = {
  agent: "bg-line-strong",
  llm: "bg-accent",
  tool: "bg-fg/55",
  mcp: "bg-fg/25",
};

const markTone: Record<SpanKind, string> = {
  agent: "bg-muted",
  llm: "bg-accent",
  tool: "bg-fg/55",
  mcp: "bg-fg/25",
};

const SECOND_MS = 1000;

/** Hierarchical trace of the sample run: nested spans on a shared time axis. */
export function TraceWaterfall() {
  const { spans, totalMs } = sampleTrace;
  // A label needs room to its right, so the last second is only a gridline.
  const ticks = Array.from({ length: Math.floor(totalMs / SECOND_MS) + 1 }, (_, i) => i).filter(
    (tick) => (tick * SECOND_MS) / totalMs < 0.9,
  );
  // One vertical gridline per second, drawn as a repeating background.
  const grid: CSSProperties = {
    backgroundImage: "linear-gradient(to right, var(--color-line) 1px, transparent 1px)",
    backgroundSize: `${(SECOND_MS / totalMs) * 100}% 100%`,
  };

  return (
    <div className="text-2xs sm:text-xs">
      <div className={`${columns} h-8 border-b border-line text-2xs text-dim`}>
        <span>Span</span>
        <span className="relative h-full">
          {ticks.map((tick) => (
            <span
              key={tick}
              className={`absolute top-1/2 -translate-y-1/2 pl-1.5 font-mono ${tick % 2 ? "max-sm:hidden" : ""}`}
              style={{ left: `${((tick * SECOND_MS) / totalMs) * 100}%` }}
            >
              {tick}s
            </span>
          ))}
        </span>
        <span className="text-right">Duration</span>
        <span className="hidden text-right sm:block">Tokens</span>
        <span className="hidden text-right sm:block">Cost</span>
      </div>
      <ol>
        {spans.map((span, index) => (
          <SpanRow key={span.id} span={span} index={index} totalMs={totalMs} grid={grid} />
        ))}
      </ol>
    </div>
  );
}

function SpanRow({ span, index, totalMs, grid }: { span: Span; index: number; totalMs: number; grid: CSSProperties }) {
  const flagged = Boolean(span.flag);
  const bar: CSSProperties & { "--d": string } = {
    left: `${(span.startMs / totalMs) * 100}%`,
    width: `${Math.max((span.durationMs / totalMs) * 100, 1)}%`,
    "--d": `${700 + index * 90}ms`,
  };

  return (
    <li className={`${columns} h-8 sm:h-9 ${flagged ? "bg-fail/[0.07]" : ""}`}>
      <span className="flex min-w-0 items-center gap-2" style={{ paddingLeft: `${span.depth * 0.875}rem` }}>
        <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-[1px] ${flagged ? "bg-fail" : markTone[span.kind]}`} />
        <span className={`truncate font-mono ${flagged ? "text-fail" : span.depth === 0 ? "text-fg" : "text-fg/85"}`}>
          {span.name}
        </span>
      </span>
      <span className="relative h-full" style={grid}>
        <span
          className={`absolute top-1/2 h-2 origin-left -translate-y-1/2 animate-draw rounded-[2px] ${
            flagged ? "bg-fail" : barTone[span.kind]
          }`}
          style={bar}
        />
      </span>
      <span className={`text-right font-mono ${flagged ? "text-fail" : "text-muted"}`}>{formatDuration(span.durationMs)}</span>
      <span className="hidden text-right font-mono text-muted sm:block">
        {span.tokens ? formatCount(span.tokens) : <Empty />}
      </span>
      <span className={`hidden text-right font-mono sm:block ${span.depth === 0 ? "text-fg" : "text-muted"}`}>
        {span.costUsd ? formatUsd(span.costUsd) : <Empty />}
      </span>
    </li>
  );
}

function Empty() {
  return <span className="text-line-strong">–</span>;
}
