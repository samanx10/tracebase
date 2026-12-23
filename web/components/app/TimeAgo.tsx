"use client";

import { useEffect, useState } from "react";

import { formatAge, formatCountdown, formatRelative, formatTimestamp } from "@/lib/format";

type Mode = "ago" | "countdown" | "age";

const FORMAT: Record<Mode, (iso: string, now: number) => string> = {
  ago: formatRelative,
  countdown: formatCountdown,
  age: formatAge,
};

/**
 * A relative time that keeps itself current (every 15 s for countdowns, else every
 * minute), with the absolute UTC time as its tooltip and machine-readable value.
 * The server renders the same text, so the first paint already reads right.
 */
export function TimeAgo({ iso, mode = "ago", className }: { iso: string; mode?: Mode; className?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), mode === "countdown" ? 15_000 : 60_000);
    return () => window.clearInterval(timer);
  }, [mode]);
  return (
    <time dateTime={iso} title={formatTimestamp(iso)} className={className} suppressHydrationWarning>
      {FORMAT[mode](iso, now)}
    </time>
  );
}
