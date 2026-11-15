/** The mark alone: a three-span waterfall on a light tile. */
export function LogoMark({ className = "size-6" }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className={className}>
      <rect width="24" height="24" rx="6" className="fill-fg" />
      <g className="fill-bg">
        <rect x="5.25" y="6.4" width="13.5" height="2.6" rx="1.3" />
        <rect x="7.9" y="10.7" width="6.4" height="2.6" rx="1.3" />
        <rect x="12.4" y="15" width="6.35" height="2.6" rx="1.3" />
      </g>
    </svg>
  );
}

/** Wordmark: the mark plus the name set in the display face. */
export function Logo() {
  return (
    <span className="inline-flex items-center gap-2.5 text-base font-medium tracking-[-0.03em] text-fg">
      <LogoMark />
      Tracebase
    </span>
  );
}
