import { PromptEditor } from "@/components/landing/PromptEditor";
import { Section, SectionHeading } from "@/components/landing/Section";
import { Terminal } from "@/components/landing/Terminal";
import { withoutTranscript, withTranscript } from "@/lib/comparison";

/** One prompt edit, then the same push without and with Tracebase, as transcripts. */
export function Comparison() {
  return (
    <Section id="compare">
      <SectionHeading id="compare" title="You change one line of a prompt. Then what happens?">
        Same agent, same edit. The only difference is whether anything checks the new version before it reaches production.
      </SectionHeading>

      <div className="reveal mt-12 sm:mt-16">
        <PromptEditor />
      </div>

      <div className="reveal mt-4 grid gap-4 md:grid-cols-2">
        <div className="min-w-0">
          <p className="mb-3 flex items-center gap-2 text-sm text-dim">
            <span aria-hidden="true" className="h-px w-4 bg-line-strong" />
            Without Tracebase
          </p>
          <Terminal title="zsh · it-triage" lines={withoutTranscript} className="opacity-80" />
        </div>
        <div className="min-w-0">
          <p className="mb-3 flex items-center gap-2 text-sm text-fg">
            <span aria-hidden="true" className="h-px w-4 bg-accent" />
            With Tracebase
          </p>
          <Terminal title="zsh · it-triage" meta="sample run" lines={withTranscript} />
        </div>
      </div>
    </Section>
  );
}
