import type { ReactNode } from "react";

/** One line of terminal output. `cmd` lines get a prompt; tones colour the whole line. */
export type TermLine =
  | { kind: "cmd"; text: string }
  | { kind: "out"; text: ReactNode; tone?: "fg" | "muted" | "dim" | "accent" | "pass" | "fail" }
  | { kind: "gap" };

const tones = {
  fg: "text-fg",
  muted: "text-muted",
  dim: "text-dim",
  accent: "text-accent",
  pass: "text-pass",
  fail: "text-fail",
} as const;

/**
 * A terminal window: title bar with the session name, then mono output.
 * Built for real CLI transcripts, so output keeps its columns; a line too long for the
 * window wraps under its text instead of scrolling sideways.
 */
export function Terminal({
  title,
  meta,
  lines,
  className = "",
}: {
  title: string;
  meta?: ReactNode;
  lines: readonly TermLine[];
  className?: string;
}) {
  return (
    <figure className={`window overflow-hidden rounded-lg ${className}`}>
      <figcaption className="flex h-9 items-center gap-3 border-b border-line bg-raised/60 px-3.5">
        <span aria-hidden="true" className="flex gap-1.5">
          <span className="size-2 rounded-full bg-line-strong" />
          <span className="size-2 rounded-full bg-line-strong" />
          <span className="size-2 rounded-full bg-line-strong" />
        </span>
        <span className="font-mono text-2xs text-dim">{title}</span>
        {meta ? <span className="ml-auto font-mono text-2xs text-dim">{meta}</span> : null}
      </figcaption>
      <pre className="px-4 py-4 font-mono text-[0.75rem] leading-[1.35rem] break-words whitespace-pre-wrap sm:px-5 sm:text-[0.8125rem] sm:leading-6">
        {lines.map((line, i) => {
          if (line.kind === "gap") return <span key={i} className="block h-3" />;
          if (line.kind === "cmd") {
            return (
              <span key={i} className="block text-fg">
                <span className="text-accent select-none">$ </span>
                {line.text}
              </span>
            );
          }
          return (
            <span key={i} className={`block pl-[9ch] -indent-[9ch] ${tones[line.tone ?? "muted"]}`}>
              {line.text}
            </span>
          );
        })}
      </pre>
    </figure>
  );
}
