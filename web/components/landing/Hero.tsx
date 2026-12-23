import type { CSSProperties } from "react";

import { AppWindow } from "@/components/landing/AppWindow";
import { BuiltOn } from "@/components/landing/BuiltOn";
import { Dither } from "@/components/landing/Dither";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { site } from "@/lib/site";

const delay = (ms: number) => ({ "--d": `${ms}ms` }) as CSSProperties;

/**
 * Headline over a faint engineering grid, then the product floating above a
 * line of light. The line is a dither field drawn in code: it reads as a
 * trace, and a highlight travels along it the way a span is recorded.
 */
export function Hero() {
  return (
    <section aria-labelledby="hero-title" className="relative isolate overflow-x-clip bg-bg">
      <div aria-hidden="true" className="grid-bg absolute inset-x-0 top-0 -z-10 h-[46rem]" />
      <div className="rails mx-auto max-w-6xl px-4 md:px-8">
        <div className="pt-14 sm:pt-20">
          <h1 id="hero-title" className="display animate-rise text-[clamp(2.375rem,6.1vw,4.375rem)]">
            Know if your agent got better
            <span className="tone block">or worse before you ship it.</span>
          </h1>
          <p className="mt-6 max-w-[35rem] animate-rise text-base text-muted sm:mt-7 sm:text-lg" style={delay(80)}>
            Tracebase runs agents durably, traces every step with its cost, and blocks a new version unless the regression
            evals pass.
          </p>
          <div className="mt-8 flex animate-rise flex-wrap items-center gap-x-6 gap-y-2 sm:mt-9" style={delay(160)}>
            <ButtonLink href={site.links.demo}>Run the demo</ButtonLink>
            {site.links.github ? (
              <ButtonLink href={site.links.github} variant="quiet" external>
                View on GitHub
              </ButtonLink>
            ) : null}
          </div>
        </div>

        <div className="relative mt-14 sm:mt-16">
          <AppWindow />
        </div>

        {/* The horizon: one line of light drawn as a dither field = a trace. A highlight travels along it. */}
        <div aria-hidden="true" className="relative h-28 sm:h-36">
          <div
            className="absolute inset-y-0 left-1/2 -z-10 w-screen -translate-x-1/2 animate-fade [--dither-light:var(--color-fg)] [--dither-tint:var(--color-accent)]"
            style={delay(500)}
          >
            <Dither variant="horizon" className="size-full" />
            <span className="trace-pulse absolute top-1/2 left-0 h-px w-56 -translate-y-1/2 bg-linear-to-r from-transparent via-accent to-transparent opacity-0 shadow-[0_0_12px_1px_var(--color-accent)]" />
          </div>
        </div>

        <BuiltOn />
      </div>
    </section>
  );
}
