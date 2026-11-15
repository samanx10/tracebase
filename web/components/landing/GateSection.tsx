import { Dither } from "@/components/landing/Dither";
import { Section, SectionHeading } from "@/components/landing/Section";
import { Terminal, type TermLine } from "@/components/landing/Terminal";
import { sampleVerdict } from "@/lib/sample-gate";

/** "Mean cost per run, v6" → "v6 cost", "Allowed increase" → "limit": CLI-sized labels. */
function shortLabel(label: string): string {
  const version = label.match(/v\d+$/)?.[0];
  if (/mean cost/i.test(label) && version) return `${version} cost`;
  if (/allowed increase/i.test(label)) return "limit";
  return label.toLowerCase();
}

/** CLI transcript of the sample verdict, built from the same data as the hero window. */
function gateTranscript(): TermLine[] {
  const { status, candidate, baseline, casesPassed, casesTotal, trials, reasons } = sampleVerdict;
  const lines: TermLine[] = [
    { kind: "cmd", text: `tracebase gate --explain ${candidate}` },
    { kind: "out", text: `gate      it-triage  ${candidate} vs ${baseline} (live)`, tone: "muted" },
    { kind: "out", text: `cases     ${casesPassed}/${casesTotal} passed · ${trials} trials each`, tone: "muted" },
    { kind: "gap" },
  ];
  reasons.forEach((reason, index) => {
    const detail = reason.detail.map((part) => (typeof part === "string" ? part : part.value)).join("");
    lines.push({ kind: "out", text: `${status}  ${index + 1}  ${reason.title.toLowerCase()}`, tone: "fail" });
    lines.push({ kind: "out", text: `         ${detail}`, tone: "fg" });
    // Evidence as short "label value" pairs, two per line, so nothing scrolls sideways.
    const pairs = reason.evidence.map((e) => `${shortLabel(e.label)} ${e.value}`);
    for (let i = 0; i < pairs.length; i += 2) {
      lines.push({ kind: "out", text: `         ${pairs.slice(i, i + 2).join("  ·  ")}`, tone: "dim" });
    }
  });
  lines.push({ kind: "gap" });
  lines.push({ kind: "out", text: `verdict   ${status} · ${candidate} blocked · ${baseline} stays live`, tone: "fg" });
  return lines;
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
