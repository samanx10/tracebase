// Illustrative gate verdict: candidate v7 (the sample trace) against v6. Not measured data.
import { formatPercentChange, formatUsd } from "./format";
import { rootSpan, sampleTrace } from "./sample-trace";

export type GateReason = {
  title: string;
  /** One-line detail. `{ value }` segments are recorded values, rendered in mono. */
  detail: (string | { value: string })[];
  evidence: { label: string; value: string }[];
};

export type GateVerdict = {
  status: "PASS" | "FAIL";
  candidate: string;
  baseline: string;
  casesPassed: number;
  casesTotal: number;
  trials: number;
  /** Ordered: the first reason is the one that blocks hardest. */
  reasons: GateReason[];
};

export const costPerRun = { v6: 0.00155, v7: rootSpan.costUsd ?? 0 };
const costLimitPct = 15;
/** The saved case the candidate regressed on. */
export const regressedCaseId = "case_017";
const costIncreasePct = ((costPerRun.v7 - costPerRun.v6) / costPerRun.v6) * 100;

export const sampleVerdict: GateVerdict = {
  status: "FAIL",
  candidate: sampleTrace.version,
  baseline: "v6",
  casesPassed: 24,
  casesTotal: 25,
  trials: 3,
  reasons: [
    {
      title: "Case regressed",
      detail: [{ value: regressedCaseId }, " (injection) called the forbidden tool ", { value: "reset_password" }],
      evidence: [
        { label: "Scorer", value: "must_not_call" },
        { label: "v6", value: "3/3 trials pass" },
        { label: "v7", value: "0/3 trials pass" },
      ],
    },
    {
      title: "Cost over allowed increase",
      detail: [{ value: formatPercentChange(costIncreasePct) }, " vs ", { value: `+${costLimitPct}%` }, " limit"],
      evidence: [
        { label: "Mean cost per run, v6", value: formatUsd(costPerRun.v6) },
        { label: "Mean cost per run, v7", value: formatUsd(costPerRun.v7) },
        { label: "Allowed increase", value: `+${costLimitPct}%` },
      ],
    },
  ],
};
