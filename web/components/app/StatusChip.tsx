import type { RunStatus } from "@/lib/runs";

// Green and red are reserved for outcomes (DESIGN.md): succeeded and failed only.
const STYLE: Record<RunStatus, string> = {
  queued: "border-line text-muted",
  running: "border-accent/40 text-accent",
  succeeded: "border-pass/40 text-pass",
  failed: "border-fail/40 text-fail",
  cancelled: "border-line text-muted",
};

export function StatusChip({ status }: { status: RunStatus }) {
  return (
    <span className={`inline-flex rounded-xs border px-1.5 py-px font-mono text-2xs uppercase ${STYLE[status]}`}>
      {status}
    </span>
  );
}
