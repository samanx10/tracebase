import { Badge } from "@/components/ui/badge";
import type { EvalStatus } from "@/lib/release";
import type { RunStatus } from "@/lib/runs";
import { cn } from "@/lib/utils";

/**
 * Status, verdict and tag are three different things (docs/UI-OVERHAUL-PLAN.md 5.3):
 * - StatusDot: a 6px dot and a sentence-case label. No border, no fill.
 * - VerdictChip: PASS / FAIL only. The one filled, uppercase badge in the app.
 * - Tag (ui/badge): neutral facts such as `eval run` or `seeded`.
 * Green and red are reserved for outcomes; running and live are the accent.
 */
type Dot = "queued" | "running" | "pass" | "fail" | "warn" | "live";

const DOT: Record<Dot, string> = {
  queued: "border border-faint",
  running: "bg-accent animate-[pulse_1.2s_ease-in-out_infinite]",
  pass: "bg-pass",
  fail: "bg-fail",
  warn: "bg-warn",
  live: "bg-accent",
};

export function StatusDot({ dot, label, className }: { dot: Dot; label: string; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-13 whitespace-nowrap text-muted", className)}>
      <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", DOT[dot])} />
      {label}
    </span>
  );
}

const RUN: Record<RunStatus, [Dot, string]> = {
  queued: ["queued", "Queued"],
  running: ["running", "Running"],
  succeeded: ["pass", "Succeeded"],
  failed: ["fail", "Failed"],
  waiting_approval: ["warn", "Needs review"],
  cancelled: ["warn", "Cancelled"],
};

export function RunStatus({ status, className }: { status: RunStatus; className?: string }) {
  const [dot, label] = RUN[status];
  return <StatusDot dot={dot} label={label} className={className} />;
}

export function VerdictChip({ verdict, className }: { verdict: "pass" | "fail"; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center rounded-xs px-1.5 font-mono text-2xs font-semibold tracking-wide uppercase",
        verdict === "pass" ? "bg-pass-soft text-pass" : "bg-fail-soft text-fail",
        className,
      )}
    >
      {verdict}
    </span>
  );
}

/** The gate's verdict once decided; the eval's state before that. */
export function EvalStatus({ status, verdict }: { status: EvalStatus; verdict: "pass" | "fail" | null }) {
  if (status === "done" && verdict) return <VerdictChip verdict={verdict} />;
  if (status === "error") return <StatusDot dot="fail" label="Error" />;
  if (status === "cancelled") return <StatusDot dot="warn" label="Cancelled" />;
  return <StatusDot dot={status === "running" ? "running" : "queued"} label={status === "running" ? "Running" : "Queued"} />;
}

export function LiveStatus() {
  return <StatusDot dot="live" label="Live" />;
}

export function Tag({ children, className }: { children: React.ReactNode; className?: string }) {
  return <Badge className={className}>{children}</Badge>;
}
