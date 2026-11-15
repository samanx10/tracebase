import type { ReactNode } from "react";

import { Section, SectionHeading } from "@/components/landing/Section";
import { VerdictChip } from "@/components/ui/VerdictChip";
import { loopNote, loopSteps, type LoopStep, type LoopStepId } from "@/lib/loop";
import { sampleVerdict } from "@/lib/sample-gate";
import { sampleTrace } from "@/lib/sample-trace";

/** The release loop as a single trace line: six steps, each leaving an artifact behind. */
export function Loop() {
  return (
    <Section id="loop">
      <div className="grid gap-x-16 gap-y-12 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="lg:sticky lg:top-28 lg:self-start">
          <SectionHeading id="loop" title="One loop, from a trace to a release.">
            A run becomes a saved case. A new version has to face every saved case. The gate decides whether the live pointer
            moves.
          </SectionHeading>
          <p className="mt-6 text-sm text-dim">{loopNote}</p>
        </div>

        <ol className="relative">
          {/* The rail: a dim track with a lit fill that grows as the list scrolls through view. */}
          <span aria-hidden="true" className="absolute top-3 bottom-3 left-[5px] w-px bg-line" />
          <span aria-hidden="true" className="rail-fill absolute top-3 bottom-3 left-[5px] w-px bg-linear-to-b from-accent via-accent/60 to-accent/10" />
          {loopSteps.map((step) => (
            <Step key={step.id} step={step} />
          ))}
        </ol>
      </div>
    </Section>
  );
}

function Step({ step }: { step: LoopStep }) {
  return (
    <li className="group/step reveal relative grid gap-x-8 gap-y-4 border-b border-line py-7 pl-9 first:pt-0 last:border-b-0 last:pb-0 sm:grid-cols-[minmax(0,1fr)_13.5rem] sm:pl-12">
      <span
        aria-hidden="true"
        className="absolute top-9 left-0 size-[11px] rounded-full border border-accent/60 bg-bg ring-4 ring-bg group-first/step:top-2"
      >
        <span className="absolute inset-[2px] rounded-full bg-accent" />
      </span>
      <div>
        <h3 className="text-lg font-medium tracking-[-0.03em] text-fg">{step.verb}</h3>
        <p className="mt-1.5 max-w-[26rem] text-sm text-muted sm:text-base">{step.line}</p>
      </div>
      <div className="flex flex-col gap-2 sm:items-end sm:text-right">
        <p className="font-mono text-sm text-fg">{step.artifact}</p>
        <p className="font-mono text-2xs text-dim">{step.detail}</p>
        {fragments[step.id]}
      </div>
    </li>
  );
}

// Small product fragments, one per step where a picture says more than the id.
const miniSpans = sampleTrace.spans.filter((span) => span.depth === 1);

const fragments: Partial<Record<LoopStepId, ReactNode>> = {
  trace: (
    <span aria-hidden="true" className="sweep relative mt-1 block h-1.5 w-full max-w-54">
      {miniSpans.map((span) => (
        <span
          key={span.id}
          className={`absolute inset-y-0 rounded-[1px] ${span.flag ? "bg-fail" : span.kind === "llm" ? "bg-accent" : "bg-fg/50"}`}
          style={{
            left: `${(span.startMs / sampleTrace.totalMs) * 100}%`,
            width: `${(span.durationMs / sampleTrace.totalMs) * 100}%`,
          }}
        />
      ))}
    </span>
  ),
  evals: (
    <span aria-hidden="true" className="sweep mt-1 flex w-full max-w-54 gap-[3px]">
      {Array.from({ length: sampleVerdict.casesTotal }, (_, i) => (
        <span key={i} className={`h-2.5 flex-1 rounded-[1px] ${i === 16 ? "bg-fail" : "bg-pass/45"}`} />
      ))}
    </span>
  ),
  gate: (
    <span className="mt-1">
      <VerdictChip status={sampleVerdict.status} />
    </span>
  ),
};
