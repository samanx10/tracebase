"use client";

import { useActionState } from "react";

import { saveSpendCap, type SettingsState } from "@/app/app/settings-actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { formatCost, plural } from "@/lib/format";
import type { SpendResponse } from "@/lib/models";

/** The project's optional daily cap on paid model turns, with today's spend beside it. */
export function SpendCap({ spend, readOnly }: { spend: SpendResponse; readOnly: boolean }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveSpendCap, { error: null });
  const { today, daily_spend_cap_usd: cap } = spend;

  return (
    <div className="flex flex-col gap-6">
      <dl className="grid gap-y-4 sm:grid-cols-3">
        <div className="flex flex-col-reverse gap-1 pr-4">
          <dt className="text-xs text-muted">Known spend today · UTC {today.day}</dt>
          <dd className="font-mono text-lg tracking-tight text-fg">≈ {formatCost(today.known_usd)}</dd>
        </div>
        <div className="flex flex-col-reverse gap-1 pr-4 sm:border-l sm:border-line sm:pl-6">
          <dt className="text-xs text-muted">Calls with unknown cost</dt>
          <dd className="font-mono text-lg tracking-tight text-fg">{today.unknown_cost_calls}</dd>
        </div>
        <div className="flex flex-col-reverse gap-1 pr-4 sm:border-l sm:border-line sm:pl-6">
          <dt className="text-xs text-muted">Daily cap</dt>
          <dd className="font-mono text-lg tracking-tight text-fg">{cap === null ? "None" : formatCost(cap)}</dd>
        </div>
      </dl>
      {today.unknown_cost_calls > 0 ? (
        <p className="text-xs text-muted">
          Today so far: ≈ {formatCost(today.known_usd)} + {plural(today.unknown_cost_calls, "call")} with unknown cost.
          Check your provider&apos;s dashboard for those.
        </p>
      ) : null}

      <ul className="flex max-w-xl list-disc flex-col gap-1.5 pl-4 text-13 text-muted marker:text-dim">
        <li>Checked before each paid model turn, so a single turn can go past the cap by its own cost.</li>
        <li>
          Calls with unknown cost (models with no price in Tracebase, like most OpenAI-compatible endpoints) are
          counted but never added to the total, so the cap can&apos;t stop them.
        </li>
        <li>Offline models are free and never capped. A run the cap stops fails with <code className="font-mono text-xs text-fg">spend_cap</code>.</li>
      </ul>

      {readOnly ? null : (
        <form action={action} className="flex flex-col gap-2">
          <label htmlFor="cap" className="text-13 text-muted">
            Daily cap in US dollars
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              id="cap"
              name="cap"
              inputMode="decimal"
              pattern="\$?[0-9]+(\.[0-9]{1,2})?"
              title="Dollars, with at most two decimals"
              placeholder="5.00"
              defaultValue={cap === null ? "" : String(cap)}
              className="w-32 font-mono"
            />
            <Button type="submit" name="intent" value="save" variant="primary" disabled={pending}>
              {pending ? <Spinner /> : null}
              Save cap
            </Button>
            {cap !== null ? (
              <Button type="submit" name="intent" value="remove" variant="ghost" disabled={pending} formNoValidate>
                Remove cap
              </Button>
            ) : null}
          </div>
          <p role={state.error ? "alert" : "status"} className={state.error ? "text-sm text-danger" : "text-xs text-muted empty:hidden"}>
            {state.error ?? (state.done ? state.message : null)}
          </p>
        </form>
      )}
    </div>
  );
}
