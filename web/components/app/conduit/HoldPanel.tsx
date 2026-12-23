"use client";

import { ArrowUpRight, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, useTransition } from "react";

import { refreshConduitHold } from "@/app/app/conduit-actions";
import { useNow } from "@/components/app/conduit/hooks";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import {
  conduitApprovalHref,
  conduitAuditHref,
  conduitDecisionLabel,
  toolLabel,
  type WithdrawState,
  withdrawLabel,
} from "@/lib/conduit";
import { formatRelative, formatTimestamp } from "@/lib/format";
import { cn } from "@/lib/utils";

// While the page is open and visible, tell the API someone is watching this often, so
// the hold is polled at least every 15 s (the API's cap while watched).
const HEARTBEAT_MS = 10_000;

export type HoldRequest = {
  id: string;
  step: number;
  tool: string;
  args: Record<string, unknown>;
  requested_at: string;
  decided_at: string | null;
  decision: string;
  call_id: string | null;
  withdraw_state?: WithdrawState;
  withdraw_error?: string | null;
  last_polled_at?: string | null;
};

/**
 * A call Conduit held (K7 slot: the run page renders one per Conduit approval). People
 * decide in Conduit; this panel shows where the call stands, checks Conduit as soon as
 * the page is visible and every few seconds while it stays open, and has "Check Conduit
 * now". After a cancel it says whether Conduit confirmed the withdrawal, and keeps the
 * link to the call in Conduit.
 */
export function HoldPanel({ runId, request, conduitWebUrl }: { runId: string; request: HoldRequest; conduitWebUrl: string | null }) {
  const router = useRouter();
  const waiting = request.decision === "pending";
  const [checking, startCheck] = useTransition();
  const [checkedAt, setCheckedAt] = useState<string | null>(request.last_polled_at ?? null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow();
  const settled = useRef(false);

  const check = useCallback(
    async (poll: boolean) => {
      const out = await refreshConduitHold(runId, poll);
      if (!out.ok) {
        if (poll) setError(out.error);
        return;
      }
      setError(null);
      if (out.checkedAt) setCheckedAt(out.checkedAt);
      if (out.decision && out.decision !== "pending") {
        if (!settled.current) {
          settled.current = true;
          setMessage(`${conduitDecisionLabel(out.decision)}. Resuming the run…`);
          router.refresh();
        }
      } else if (poll && out.polled) {
        setMessage("Still waiting for a decision in Conduit.");
      }
    },
    [router, runId],
  );

  // Visible: ask Conduit now, then keep a heartbeat going. Hidden: stop.
  useEffect(() => {
    if (!waiting) return;
    let timer: number | undefined;
    const start = () => {
      void check(true);
      window.clearInterval(timer);
      timer = window.setInterval(() => void check(false), HEARTBEAT_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") start();
      else window.clearInterval(timer);
    };
    if (document.visibilityState === "visible") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [check, waiting]);

  const approveHref = request.call_id ? conduitApprovalHref(conduitWebUrl, request.call_id) : null;
  const auditHref = conduitAuditHref(conduitWebUrl, runId);
  const withdraw = request.decision === "cancelled" ? withdrawLabel(request.withdraw_state ?? null, request.withdraw_error ?? null) : null;

  return (
    <div className={cn("rounded-md border border-line bg-surface p-4 sm:p-5", waiting && "border-warn/40")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className={cn("flex items-center gap-2 text-sm font-medium", waiting && "text-warn")}>
          <ShieldCheck className="size-4" />
          {conduitDecisionLabel(request.decision)}
        </h2>
        <span className="font-mono text-xs text-muted">
          Step {request.step} · {formatTimestamp(request.decided_at ?? request.requested_at)}
        </span>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-sm wrap-anywhere">
        <span>{toolLabel(request.tool)}</span>
        <span className="text-muted">{JSON.stringify(request.args)}</span>
      </div>
      <p className="mt-2 text-sm leading-relaxed text-muted">{explain(request.decision)}</p>
      {withdraw ? (
        <p className={cn("mt-2 text-sm", withdraw.tone === "warn" ? "text-warn" : withdraw.tone === "ok" ? "text-fg" : "text-muted")}>
          {withdraw.text}
        </p>
      ) : null}
      {waiting ? (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={checking}
            onClick={() => startCheck(() => check(true))}
          >
            {checking ? <Spinner /> : null}
            Check Conduit now
          </Button>
          <span aria-live="polite" className="text-xs text-muted">
            {error ? (
              <span className="text-danger">{error}</span>
            ) : (
              (message ??
              (checkedAt
                ? `Checked ${now ? formatRelative(checkedAt, now) : formatTimestamp(checkedAt)}. This page keeps checking while it's open.`
                : "This page checks Conduit every few seconds while it's open."))
            )}
          </span>
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-13">
        {(waiting || request.decision === "cancelled") && approveHref ? (
          <a href={approveHref} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent underline-offset-4 hover:underline">
            {waiting ? "Review in Conduit" : "Open the call in Conduit"} <ArrowUpRight className="size-3.5" />
          </a>
        ) : null}
        {auditHref ? (
          <a href={auditHref} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent underline-offset-4 hover:underline">
            Audit rows for this run <ArrowUpRight className="size-3.5" />
          </a>
        ) : null}
        {!conduitWebUrl ? <span className="text-xs text-muted">Add Conduit&apos;s web URL in Settings to link here.</span> : null}
        {request.call_id ? <span className="font-mono text-xs text-dim">call {request.call_id}</span> : null}
      </div>
    </div>
  );
}

function explain(decision: string): string {
  switch (decision) {
    case "pending":
      return "Conduit held this call at its risk gate. A person approves or rejects it in Conduit, with exactly these arguments; this run resumes on its own once they decide.";
    case "cancelled":
      return "This run was cancelled here, so Tracebase asked Conduit to withdraw the call.";
    case "disconnected":
      return "Conduit was disconnected before anyone decided. The run continued with a tool error, and the call was withdrawn in Conduit where possible.";
    case "withdrawn":
      return "The call was withdrawn in Conduit and did not run. The run continued without it.";
    case "expired":
      return "Nobody decided in Conduit before the call expired. The run continued without it.";
    default:
      return "Decided in Conduit. The run continued with Conduit's outcome as the tool result.";
  }
}
