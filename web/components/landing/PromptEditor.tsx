import { promptFile } from "@/lib/comparison";

/**
 * The edited prompt as an editor would show it: file tabs, line numbers, a
 * diff gutter, and a status bar. Context lines stay quiet; the change is lit.
 */
export function PromptEditor() {
  const { tabs, lines, version, stats } = promptFile;
  // Removed lines have no number in the new file; everything else counts up.
  const numbers = lines.reduce<(number | null)[]>((acc, line) => {
    const last = acc.findLast((n) => n !== null) ?? 0;
    acc.push(line.kind === "removed" ? null : last + 1);
    return acc;
  }, []);
  return (
    <figure className="window overflow-hidden rounded-lg">
      <figcaption className="flex h-10 items-stretch border-b border-line bg-raised/60 text-2xs">
        {tabs.map((tab) => (
          <span
            key={tab.name}
            className={`flex items-center gap-2 border-r border-line px-3.5 font-mono ${
              tab.active ? "relative bg-surface text-fg" : "text-dim max-sm:hidden"
            }`}
          >
            {tab.active ? <span aria-hidden="true" className="absolute inset-x-0 top-0 h-px bg-accent" /> : null}
            <FileGlyph />
            {tab.name}
            {tab.active ? <span aria-hidden="true" className="size-1.5 rounded-full bg-accent" title="modified" /> : null}
          </span>
        ))}
        <span className="ml-auto flex items-center gap-2 px-3.5 font-mono text-dim">
          <span className="rounded-xs border border-line px-1.5 py-0.5">{version.from}</span>
          <span aria-hidden="true">→</span>
          <span className="sr-only">to</span>
          <span className="rounded-xs border border-accent/40 bg-accent/10 px-1.5 py-0.5 text-accent">{version.to}</span>
        </span>
      </figcaption>

      <div className="py-3 font-mono text-[0.75rem] leading-6 sm:text-[0.8125rem]">
        <table className="w-full border-collapse">
          <caption className="sr-only">Diff of {tabs.find((t) => t.active)?.name}: one line removed, one added</caption>
          <tbody>
            {lines.map((line, i) => {
              const row =
                line.kind === "added"
                  ? "bg-accent/[0.07]"
                  : line.kind === "removed"
                    ? "bg-fg/[0.035]"
                    : "";
              return (
                <tr key={i} className={row}>
                  <td className="w-12 pr-3 text-right align-top text-dim/70 select-none sm:w-14">
                    {numbers[i]}
                  </td>
                  <td
                    className={`w-6 text-center align-top select-none ${
                      line.kind === "added" ? "text-accent" : "text-dim"
                    }`}
                    aria-hidden="true"
                  >
                    {line.kind === "added" ? "+" : line.kind === "removed" ? "−" : ""}
                  </td>
                  <td
                    className={`pr-4 max-sm:break-words max-sm:whitespace-pre-wrap sm:pr-6 sm:whitespace-pre ${
                      line.kind === "added"
                        ? "text-fg"
                        : line.kind === "removed"
                          ? "text-dim line-through decoration-dim/60"
                          : line.kind === "heading"
                            ? "text-muted"
                            : "text-dim"
                    }`}
                  >
                    {line.kind === "added" ? <span className="sr-only">Added: </span> : null}
                    {line.kind === "removed" ? <span className="sr-only">Removed: </span> : null}
                    {line.text}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex h-8 items-center gap-4 border-t border-line bg-raised/60 px-3.5 font-mono text-2xs text-dim">
        <span>Markdown</span>
        <span>
          <span className="text-accent">+{stats.added}</span> −{stats.removed}
        </span>
        <span className="ml-auto max-sm:hidden">{stats.note}</span>
      </div>
    </figure>
  );
}

function FileGlyph() {
  return (
    <svg aria-hidden="true" viewBox="0 0 12 12" className="size-3 shrink-0 fill-none stroke-current">
      <path d="M3 1.5h4l2.5 2.5v6.5H3z" strokeWidth="1" />
      <path d="M7 1.5V4h2.5" strokeWidth="1" />
    </svg>
  );
}
