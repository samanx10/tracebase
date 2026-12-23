import { Dither } from "@/components/landing/Dither";
import { Section } from "@/components/landing/Section";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { site } from "@/lib/site";

/**
 * The close. A dithered beam of light landing on the floor: the place the
 * version that passed gets promoted to. The beam keeps to the right half so
 * it never sits behind the copy, and phones get the copy alone.
 */
export function FinalCta() {
  return (
    <Section
      id="run"
      backdrop={
        <div
          aria-hidden="true"
          className="absolute inset-0 -z-10 [--dither-light:var(--color-fg)] [--dither-tint:var(--color-accent)] [mask-image:linear-gradient(to_right,transparent_52%,black_68%)] max-lg:hidden"
        >
          <Dither variant="beam" className="size-full" />
        </div>
      }
    >
      <div className="reveal max-w-2xl">
        <h2 id="run-title" className="display text-[clamp(2rem,4.6vw,3.25rem)]">
          Promote what passed.
          <span className="tone block">Hold what did not.</span>
        </h2>
        <p className="mt-6 max-w-[32rem] text-base text-muted sm:text-lg">
          The demo opens a seeded workspace with the IT triage agent. No account needed: run it, read the trace, then
          change the prompt and watch the gate decide.
        </p>
        <p className="mt-4 max-w-[32rem] text-sm text-dim">
          Tracebase is free because you bring your own model key: Anthropic, any OpenAI-compatible endpoint, Gemini or
          a local model. Without a key, the offline models run the full demo.
        </p>
        <div className="mt-9 flex flex-wrap items-center gap-x-6 gap-y-2">
          <ButtonLink href={site.links.demo}>Run the demo</ButtonLink>
          {site.links.readme ? (
            <ButtonLink href={site.links.readme} variant="quiet" external>
              Read the README
            </ButtonLink>
          ) : null}
        </div>
      </div>
    </Section>
  );
}
