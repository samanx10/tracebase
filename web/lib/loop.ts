// The release loop. Each step names the artifact it leaves behind, taken from
// the illustrative sample run (see sample-trace.ts and sample-gate.ts).
import { formatDuration, formatUsd } from "./format";
import { cliReasons, regressedCaseId, sampleVerdict } from "./sample-gate";
import { rootSpan, sampleTrace } from "./sample-trace";

export type LoopStepId = "trace" | "save" | "version" | "evals" | "gate" | "release";

export type LoopStep = {
  id: LoopStepId;
  verb: string;
  line: string;
  /** Mono artifact shown beside the step: what exists after it ran. */
  artifact: string;
  detail: string;
};

export const loopSteps: LoopStep[] = [
  {
    id: "trace",
    verb: "Trace",
    line: "Every model and tool call is recorded as a span, with tokens and cost.",
    artifact: sampleTrace.runId,
    detail: `${sampleTrace.spans.length} spans · ${formatDuration(rootSpan.durationMs)} · ${formatUsd(rootSpan.costUsd ?? 0)}`,
  },
  {
    id: "save",
    verb: "Save as case",
    line: "Keep the input and the recorded tool outputs, so the run can be replayed.",
    artifact: regressedCaseId,
    detail: "input + 3 recorded tool outputs",
  },
  {
    id: "version",
    verb: "New version",
    line: "Change the prompt, the model or the tools. The live version is untouched.",
    artifact: `${sampleVerdict.baseline} → ${sampleVerdict.candidate}`,
    detail: "prompt edited · 1 line",
  },
  {
    id: "evals",
    verb: "Run evals",
    line: "Replay every saved case against the candidate, several trials each.",
    artifact: `${sampleVerdict.casesTotal} cases × ${sampleVerdict.trials} trials`,
    detail: `${sampleVerdict.casesPassed} pass · ${sampleVerdict.casesTotal - sampleVerdict.casesPassed} regressed`,
  },
  {
    id: "gate",
    verb: "Gate",
    line: "One verdict, PASS or FAIL, with the reasons in the order they block.",
    artifact: `gate ${sampleVerdict.candidate}`,
    detail: `${cliReasons.length} reasons`,
  },
  {
    id: "release",
    verb: "Promote or roll back",
    line: "Promotion is a pointer flip. A failed candidate never moves it.",
    artifact: `live → ${sampleVerdict.baseline}`,
    detail: "pointer unchanged",
  },
];

export const loopNote = "Artifacts are from the sample run at the top of the page.";
