import type { ReactNode } from "react";

type SectionProps = {
  id: string;
  children: ReactNode;
  /** Layout for the content column. Defaults to the shared `section-y` rhythm. */
  className?: string;
  /** Full-bleed layer behind the column (photographs). */
  backdrop?: ReactNode;
};

/**
 * A page band: full-width hairline on top, dashed rails down the sides of the
 * content column, and a crosshair where they meet. The heading inside must
 * carry the id `${id}-title`.
 */
export function Section({ id, children, className = "section-y", backdrop }: SectionProps) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="relative isolate overflow-x-clip border-t border-line bg-bg">
      {backdrop}
      <div className={`rails mx-auto max-w-6xl px-4 md:px-8 ${className}`}>
        <span aria-hidden="true" className="cross -left-1" />
        <span aria-hidden="true" className="cross -right-1" />
        {children}
      </div>
    </section>
  );
}

type SectionHeadingProps = {
  id: string;
  /** First line, in the foreground colour. */
  title: string;
  /** Second line, in grey: the two-tone headline. Reserved for the hero and the close. */
  tone?: string;
  children?: ReactNode;
};

export function SectionHeading({ id, title, tone, children }: SectionHeadingProps) {
  return (
    <div className="reveal max-w-3xl">
      <h2 id={`${id}-title`} className="display text-[clamp(2rem,4.6vw,3.25rem)]">
        {title}
        {tone ? <span className="tone block">{tone}</span> : null}
      </h2>
      {children ? <p className="mt-5 max-w-[34rem] text-base text-muted sm:mt-6 sm:text-lg">{children}</p> : null}
    </div>
  );
}
