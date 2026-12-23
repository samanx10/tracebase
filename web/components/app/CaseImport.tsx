"use client";

import { Download, FileUp, ListPlus } from "lucide-react";
import { startTransition, useActionState, useId, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { importCases, type ImportState } from "@/app/app/release-actions";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import {
  countRows,
  detectFormat,
  type ImportFormat,
  precheck,
  templateCsv,
  templateJsonl,
} from "@/lib/case-import";
import { plural } from "@/lib/format";
import { CATEGORIES } from "@/lib/release";
import type { OutputPreset } from "@/lib/runs";
import { cn } from "@/lib/utils";

type Props = {
  agentId: string;
  agentSlug: string;
  preset: OutputPreset;
  schema?: Record<string, unknown> | null;
  /** "lines": the Add-cases sheet (one input per line). "file": CSV or JSONL. */
  mode: "lines" | "file";
  disabled?: boolean;
};

const FORMAT_LABEL: Record<ImportFormat, string> = { jsonl: "JSONL", csv: "CSV", lines: "One input per line" };

function download(name: string, body: string, type: string) {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Adds many cases at once. Every row is checked first (a dry run) and the report says
 * what is wrong with which row; then the valid rows are imported in one go.
 */
export function CaseImport({ agentId, agentSlug, preset, schema, mode, disabled }: Props) {
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState("");
  const [filename, setFilename] = useState<string | null>(null);
  const [category, setCategory] = useState("");
  // The content the last dry run checked: editing it means checking again.
  const [checkedContent, setCheckedContent] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const id = useId();
  const format: ImportFormat = mode === "lines" ? "lines" : detectFormat(content, filename);
  const problem = content ? precheck(content, format) : null;
  const rows = useMemo(() => (content ? countRows(content, format) : 0), [content, format]);
  const [state, action, pending] = useActionState(async (prev: ImportState, form: FormData) => {
    const next = await importCases(prev, form);
    if (next.done && next.report) {
      toast.success(`Imported ${plural(next.report.created, "case")}.`);
      if (!next.report.invalid) {
        setOpen(false);
        setContent("");
        setFilename(null);
      }
    }
    return next;
  }, { error: null, report: null });
  const report = state.report;
  const checked = Boolean(report?.dry_run && checkedContent === content);
  const needsCategory = mode === "lines" && preset === "triage";

  const send = (dryRun: boolean) => {
    const data = new FormData();
    data.set("agentId", agentId);
    data.set("format", format);
    data.set("content", content);
    data.set("dryRun", String(dryRun));
    if (needsCategory) data.set("category", category);
    if (dryRun) setCheckedContent(content);
    startTransition(() => action(data));
  };

  return (
    <Sheet open={open} onOpenChange={(next) => !pending && setOpen(next)}>
      <SheetTrigger asChild>
        <Button size="sm" variant={mode === "lines" ? "secondary" : "ghost"} disabled={disabled}>
          {mode === "lines" ? <ListPlus /> : <FileUp />}
          {mode === "lines" ? "Add cases" : "Import"}
        </Button>
      </SheetTrigger>
      <SheetContent className="flex w-full flex-col gap-0 overflow-y-auto sm:max-w-xl">
        <SheetHeader className="border-b border-line">
          <SheetTitle>{mode === "lines" ? "Add cases" : "Import cases"}</SheetTitle>
          <SheetDescription>
            {mode === "lines"
              ? "Paste one input per line. Each becomes a case with the same expectation."
              : "Upload or paste CSV or JSONL, up to 500 rows. Rows are checked before anything is saved."}
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-4 p-4">
          {mode === "file" ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={file}
                type="file"
                accept=".csv,.jsonl,.ndjson,text/csv,application/x-ndjson"
                className="sr-only"
                // "Choose a file" below opens it; keep the native control out of the tab
                // order and the accessibility tree so there is one control, not two.
                tabIndex={-1}
                aria-hidden="true"
                id={`${id}-file`}
                onChange={async (event) => {
                  const picked = event.target.files?.[0];
                  if (!picked) return;
                  if (picked.size > 2_000_000) {
                    toast.error("That file is over 2 MB. Split it into smaller files.");
                    return;
                  }
                  setFilename(picked.name);
                  setContent(await picked.text());
                }}
              />
              <Button type="button" size="sm" onClick={() => file.current?.click()}>
                <FileUp />
                Choose a file
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => download(`${agentSlug}-cases-template.csv`, templateCsv(preset, schema), "text/csv")}
              >
                <Download />
                CSV template
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() =>
                  download(`${agentSlug}-cases-template.jsonl`, templateJsonl(preset, schema), "application/x-ndjson")
                }
              >
                <Download />
                JSONL template
              </Button>
            </div>
          ) : null}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-content`} className="text-xs font-normal text-muted">
              {mode === "lines" ? "Inputs, one per line" : filename ? `From ${filename}` : "Or paste it here"}
            </Label>
            <Textarea
              id={`${id}-content`}
              rows={12}
              value={content}
              spellCheck={false}
              onChange={(event) => {
                setContent(event.target.value);
                setFilename(null);
              }}
              className="border-line-strong bg-bg/60 font-mono text-xs"
              placeholder={
                mode === "lines"
                  ? "My laptop won't boot\nThe printer on floor 3 is jammed"
                  : templateCsv(preset, schema).split(/\r?\n/)[0]
              }
            />
            <p className="text-xs text-dim">
              {content ? `${FORMAT_LABEL[format]} · ${rows === null ? "?" : plural(rows, "row")}` : null}
            </p>
          </div>
          {needsCategory ? (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${id}-category`} className="text-xs font-normal text-muted">
                Correct category for every line
              </Label>
              <select
                id={`${id}-category`}
                value={category}
                onChange={(event) => setCategory(event.target.value)}
                className="h-8 w-44 rounded-sm border border-line-strong bg-bg/60 px-2 font-mono text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent"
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
            </div>
          ) : mode === "lines" ? (
            <p className="text-xs text-muted">
              Each case checks that the answer is valid output. Edit a case afterwards to add checks on its fields.
            </p>
          ) : null}

          {problem ? <p role="alert" className="text-sm text-warn">{problem}</p> : null}
          <p role="alert" className="text-sm text-danger empty:hidden">
            {state.error}
          </p>

          {report ? (
            <div className="flex flex-col gap-2" aria-live="polite">
              <p className="text-sm">
                {report.dry_run
                  ? `${plural(report.valid, "row")} ready to import${report.invalid ? `, ${report.invalid} with problems` : ""}.`
                  : `Imported ${plural(report.created, "case")}${report.invalid ? `; skipped ${plural(report.invalid, "row")} with problems` : ""}.`}
              </p>
              {report.invalid ? (
                <ul className="max-h-60 divide-y divide-line overflow-y-auto rounded-sm border border-line text-xs">
                  {report.report
                    .filter((r) => !r.ok)
                    .map((r) => (
                      <li key={r.row} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2 px-3 py-2">
                        <span className="font-mono text-muted">Row {r.row}</span>
                        <span className="wrap-anywhere text-fail">{r.error}</span>
                      </li>
                    ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
            <Button
              type="button"
              variant={checked ? "secondary" : "primary"}
              disabled={pending || !content.trim() || Boolean(problem) || (needsCategory && !category)}
              onClick={() => send(true)}
            >
              {pending ? "Checking…" : "Check rows"}
            </Button>
            <Button
              type="button"
              variant="primary"
              className={cn(!checked && "hidden")}
              disabled={pending || !checked || !report?.valid}
              onClick={() => send(false)}
            >
              Import {report ? plural(report.valid, "case") : "cases"}
            </Button>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
