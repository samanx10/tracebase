"use client";

import { Plus, X } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { modelToolName, toolLabel } from "@/lib/conduit";
import { type CheckRow, OPS, toRows } from "@/lib/expectations";
import { CATEGORIES, type CheckOp, type Expectations } from "@/lib/release";
import type { OutputPreset } from "@/lib/runs";

type Props = {
  /** Triage agents pick a category; others write JSON-path checks. */
  preset: OutputPreset;
  initial?: Expectations | null;
  /** Triage only: the category to start on. Null leaves the choice to the person. */
  suggestedCategory?: string | null;
  /** Check rows to start with when `initial` has none (from the run's output). */
  suggestedRows?: CheckRow[];
  /** Tools a case may require (a run's successful calls, or the agent's tools). */
  requirable: string[];
  /** Tools a case may forbid (the agent's tools). */
  forbiddable: string[];
};

const selectClass =
  "h-8 rounded-sm border border-line-strong bg-bg/60 px-2 text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent";

/**
 * What a correct answer looks like (contract K5). Submits `category` or `checks` (JSON
 * of the rows), plus `required` and `forbidden` tool names, to the case actions.
 */
export function ExpectationEditor({ preset, initial, suggestedCategory, suggestedRows, requirable, forbiddable }: Props) {
  const id = useId();
  const triage = preset === "triage" && (!initial || !initial.checks);
  const [rows, setRows] = useState<CheckRow[]>(() => {
    const fromInitial = toRows(initial?.checks);
    if (fromInitial.length) return fromInitial;
    return suggestedRows?.length ? suggestedRows : [{ path: "$", op: "exists", value: "" }];
  });
  // Cases store model-facing names (conduit__x); versions list conduit.x. Compare one way.
  const required = new Set((initial?.must_call ?? []).map(modelToolName));
  const forbidden = new Set((initial?.must_not_call ?? []).map(modelToolName));
  const requireList = [...new Set([...requirable.map(modelToolName), ...required])];
  const forbidList = [...new Set([...forbiddable.map(modelToolName), ...forbidden])];

  const update = (i: number, patch: Partial<CheckRow>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <div className="flex flex-col gap-4">
      {triage ? (
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-category`} className="text-xs font-normal text-muted">
            Correct category
          </Label>
          <select
            id={`${id}-category`}
            name="category"
            required
            defaultValue={initial?.category ?? suggestedCategory ?? ""}
            className={`${selectClass} w-44 font-mono`}
          >
            <option value="" disabled>
              Choose…
            </option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          {!suggestedCategory && !initial?.category ? (
            <p className="text-xs text-dim">The run gave no category, so choose the one a correct answer has.</p>
          ) : null}
        </div>
      ) : (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-xs text-muted">
            Checks on the output. <code className="font-mono">$</code> is the whole answer; <code className="font-mono">$.field</code> a field in it.
          </legend>
          <input type="hidden" name="checks" value={JSON.stringify(rows)} />
          {rows.map((row, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_8rem_minmax(0,1fr)_auto] items-center gap-2">
              <Input
                aria-label={`Check ${i + 1} path`}
                value={row.path}
                placeholder="$.field"
                spellCheck={false}
                onChange={(event) => update(i, { path: event.target.value })}
                className="border-line-strong bg-bg/60 font-mono text-xs"
              />
              <select
                aria-label={`Check ${i + 1} operator`}
                value={row.op}
                onChange={(event) => update(i, { op: event.target.value as CheckOp })}
                className={`${selectClass} text-xs`}
              >
                {OPS.map((o) => (
                  <option key={o.op} value={o.op}>
                    {o.label}
                  </option>
                ))}
              </select>
              <Input
                aria-label={`Check ${i + 1} value`}
                value={row.value}
                disabled={row.op === "exists"}
                placeholder={row.op === "one_of" ? "a, b, c" : row.op === "exists" ? "" : "value"}
                onChange={(event) => update(i, { value: event.target.value })}
                className="border-line-strong bg-bg/60 font-mono text-xs"
              />
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                aria-label={`Remove check ${i + 1}`}
                onClick={() => setRows(rows.filter((_, j) => j !== i))}
              >
                <X />
              </Button>
            </div>
          ))}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="w-fit"
            disabled={rows.length >= 20}
            onClick={() => setRows([...rows, { path: "$.", op: "equals", value: "" }])}
          >
            <Plus />
            Add check
          </Button>
          <p className="text-xs text-dim">Numbers, true, false and null are compared as JSON; anything else as text.</p>
        </fieldset>
      )}
      {requireList.length || forbidList.length ? (
        <div className="grid gap-4 sm:grid-cols-2">
          {requireList.length ? (
            <fieldset className="flex flex-col gap-1">
              <legend className="mb-1 text-xs text-muted">Must call successfully</legend>
              {requireList.map((name) => (
                <label key={name} className="flex min-h-8 items-center gap-2 font-mono text-xs">
                  <input type="checkbox" name="required" value={name} defaultChecked={required.has(name)} className="accent-accent" />
                  {toolLabel(name)}
                </label>
              ))}
            </fieldset>
          ) : null}
          {forbidList.length ? (
            <fieldset className="flex flex-col gap-1">
              <legend className="mb-1 text-xs text-muted">Must never call</legend>
              {forbidList.map((name) => (
                <label key={name} className="flex min-h-8 items-center gap-2 font-mono text-xs">
                  <input type="checkbox" name="forbidden" value={name} defaultChecked={forbidden.has(name)} className="accent-accent" />
                  {toolLabel(name)}
                </label>
              ))}
            </fieldset>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
