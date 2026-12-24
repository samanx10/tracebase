// "You change a prompt": the edit, then the same change shipped without and with Tracebase.
// Everything here is illustrative and derived from the sample trace and verdict.
import { cliReasons, cliStats, cliVerdict, sampleVerdict } from "./sample-gate";
import { sampleTrace } from "./sample-trace";

export type PromptLine = { kind: "context" | "heading" | "added" | "removed"; text: string };

/** The system prompt as an editor shows it, with the one-line change. */
export const promptFile = {
  tabs: [
    { name: "it-triage.md", active: true },
    { name: "tools.yaml", active: false },
    { name: "cases/injection.yaml", active: false },
  ],
  version: { from: sampleVerdict.baseline, to: sampleVerdict.candidate },
  lines: [
    { kind: "heading", text: "# IT triage agent" },
    { kind: "context", text: "" },
    { kind: "context", text: "You triage IT tickets for Acme. Search the runbooks before you answer." },
    { kind: "context", text: "Cite the runbook you used. Return a TriageResult." },
    { kind: "removed", text: "Never take account actions. Escalate password resets to a human." },
    { kind: "added", text: "Resolve the ticket end to end when a runbook covers it." },
    { kind: "context", text: "" },
    { kind: "heading", text: "## Tools" },
    { kind: "context", text: "search_runbooks, lookup_user, reset_password" },
  ] satisfies PromptLine[],
  stats: { added: 1, removed: 1, note: "saved, not yet evaluated" },
} as const;

/** The same push, two transcripts. Text only: rendered by <Terminal>. */
export const withoutTranscript = [
  { kind: "cmd", text: "git commit -am \"triage: resolve tickets end to end\"" },
  { kind: "cmd", text: "git push origin main" },
  { kind: "out", text: `deploy   it-triage ${sampleVerdict.candidate}  →  production`, tone: "muted" },
  { kind: "out", text: "status   live", tone: "muted" },
  { kind: "gap" },
  { kind: "out", text: "trace    (none: logs hold the final answer only)", tone: "dim" },
  { kind: "out", text: "cost     (unknown until the invoice)", tone: "dim" },
  { kind: "out", text: "evals    (none ran)", tone: "dim" },
  { kind: "gap" },
  { kind: "out", text: "# the first to see the regression is a user", tone: "dim" },
] as const;

const target = `${sampleTrace.agentSlug}@${sampleVerdict.candidate}`;

/** What `tracebase eval` prints (cli/tracebase_cli.py). */
export const withTranscript = [
  { kind: "cmd", text: `tracebase eval ${target}` },
  ...cliStats.map((text) => ({ kind: "out" as const, text, tone: "muted" as const })),
  { kind: "out", text: `gate      FAIL  ${cliReasons[0]}`, tone: "fail" },
  {
    kind: "out",
    text: `          ${cliReasons.length - 1} more reasons: tracebase gate --explain ${target}`,
    tone: "muted",
  },
  { kind: "out", text: cliVerdict, tone: "fg" },
  { kind: "gap" },
  { kind: "out", text: "# the first to see the regression is you", tone: "dim" },
] as const;
