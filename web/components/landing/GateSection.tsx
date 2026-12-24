import { Dither } from "@/components/landing/Dither";
import { Section, SectionHeading } from "@/components/landing/Section";
import { Terminal, type TermLine } from "@/components/landing/Terminal";
import { cliFailedCase, cliReasons, cliStats, cliSummary, cliVerdict, sampleVerdict } from "@/lib/sample-gate";
import { sampleTrace } from "@/lib/sample-trace";

/** What `tracebase gate --explain` prints for the sample verdict (cli/tracebase_cli.py). */
function gateTranscript(): TermLine[] {
  const { candidate, baseline } = sampleVerdict;
  return [
    { kind: "cmd", text: `tracebase gate --explain ${candidate}` },
    { kind: "out", text: `gate      ${sampleTrace.agentSlug}  ${candidate} vs ${baseline} (baseline)`, tone: "muted" },
    ...cliStats.map((text): TermLine => ({ kind: "out", text, tone: "muted" })),
    { kind: "gap" },
    ...cliReasons.map((reason, i): TermLine => ({ kind: "out", text: `FAIL  ${i + 1}  ${reason}`, tone: "fail" })),
    { kind: "out", text: `      -  ${cliSummary}`, tone: "dim" },
    { kind: "gap" },
    { kind: "out", text: "failed cases", tone: "dim" },
    { kind: "out", text: `  ${cliFailedCase}`, tone: "muted" },
    { kind: "gap" },
    { kind: "out", text: cliVerdict, tone: "fg" },
  ];
}

/** The gate, close up: the CLI's verdict beside a dithered gate of light. */
export function GateSection() {
  return (
    <Section id="gate">
      <SectionHeading id="gate" title="A verdict you can act on, with reasons in the order they block.">
        The gate does not hand you a score to interpret. It says PASS or FAIL, names the case that regressed and the limit
        that was crossed, and leaves the live version where it is.
      </SectionHeading>

      <div className="reveal mt-12 grid overflow-hidden rounded-lg border border-line sm:mt-16 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <div className="bg-surface/40 p-3 sm:p-6">
          <Terminal title="zsh · tracebase" meta="sample run" lines={gateTranscript()} />
        </div>

        <div className="relative min-h-72 border-line bg-bg max-lg:border-t lg:border-l [--dither-light:var(--color-fg)] [--dither-tint:var(--color-accent)]">
          <Dither variant="pane" className="absolute inset-0 size-full" />
          <p className="absolute top-4 left-4 font-mono text-2xs tracking-wide text-dim uppercase">The gate</p>
          <dl className="absolute inset-x-4 bottom-4 grid grid-cols-2 gap-4 font-mono text-2xs">
            <div className="justify-self-start bg-bg/85 pr-2">
              <dt className="text-dim">candidate</dt>
              <dd className="text-fail">{sampleVerdict.candidate} · held</dd>
            </div>
            <div className="justify-self-end bg-bg/85 pl-2 text-right">
              <dt className="text-dim">live</dt>
              <dd className="text-fg">{sampleVerdict.baseline} · unchanged</dd>
            </div>
          </dl>
        </div>
      </div>
    </Section>
  );
}
