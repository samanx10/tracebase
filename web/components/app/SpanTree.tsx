"use client";

import { Link2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { CopyButton } from "@/components/app/CopyButton";
import { Button } from "@/components/ui/button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { toolLabel } from "@/lib/conduit";
import { formatCost, formatCount, formatDuration } from "@/lib/format";
import { keyScopeLabel, runErrorInfo } from "@/lib/models";
import type { Span } from "@/lib/runs";
import { spanFromHash, spanTree } from "@/lib/span-tree";
import { cn } from "@/lib/utils";

const FILTERS = ["All", "Model", "Tool", "Errors"] as const;
type Filter = (typeof FILTERS)[number];

function matches(span: Span, filter: Filter): boolean {
  if (filter === "Model") return span.kind === "llm";
  if (filter === "Tool") return span.kind === "tool";
  if (filter === "Errors") return span.status === "error";
  return true;
}

/**
 * The trace as a split pane: the span tree with its waterfall on the left (indented by
 * parent), the selected span's timing, attributes and payloads on the right. The
 * selection is the URL hash (`#span-<id>`), so a link opens the same span.
 */
export function SpanTree({ spans, auditHref }: { spans: Span[]; auditHref: string | null }) {
  const tree = useMemo(() => spanTree(spans), [spans]);
  const total = Math.max(1, ...spans.map((s) => s.offset_ms + (s.duration_ms ?? 0)));
  const [filter, setFilter] = useState<Filter>("All");
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    const read = () => {
      const id = spanFromHash(window.location.hash);
      if (id && spans.some((s) => s.id === id)) {
        setSelected(id);
        document.getElementById(`span-${id}`)?.scrollIntoView({ block: "nearest" });
      }
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, [spans]);

  const current = spans.find((s) => s.id === selected) ?? spans.find((s) => s.status === "error") ?? spans[0];
  const visible = tree.filter((t) => matches(t.span, filter));

  const select = (id: string) => {
    setSelected(id);
    window.history.replaceState(null, "", `#span-${id}`);
  };

  const list = (
    <div className="flex h-full min-w-0 flex-col">
      <div role="group" aria-label="Filter spans" className="flex flex-wrap gap-1 border-b border-line p-2">
        {FILTERS.map((name) => (
          <Button
            key={name}
            size="sm"
            variant="ghost"
            aria-pressed={filter === name}
            className="aria-pressed:bg-raised aria-pressed:text-accent"
            onClick={() => setFilter(name)}
          >
            {name}
            <span className="font-mono text-xs">{spans.filter((s) => matches(s, name)).length}</span>
          </Button>
        ))}
      </div>
      <ol aria-label="Spans" className="min-h-0 flex-1 divide-y divide-line overflow-y-auto">
        {visible.map(({ span, depth }) => {
          const left = (span.offset_ms / total) * 100;
          const width = Math.max(0.8, ((span.duration_ms ?? 0) / total) * 100);
          const bar = span.status === "error" ? "bg-fail" : span.kind === "llm" ? "bg-accent" : "bg-muted/70";
          const active = current?.id === span.id;
          return (
            <li key={span.id} id={`span-${span.id}`}>
              <button
                type="button"
                aria-current={active ? "true" : undefined}
                onClick={() => select(span.id)}
                className={cn(
                  "grid w-full grid-cols-[minmax(0,1fr)_4.5rem] items-center gap-x-3 gap-y-1.5 px-3 py-2.5 text-left font-mono text-xs hover:bg-raised/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
                  active && "bg-raised",
                )}
              >
                <span className="flex min-w-0 items-center gap-1.5" style={{ paddingLeft: `${Math.min(depth, 8) * 0.875}rem` }}>
                  <span
                    aria-hidden="true"
                    className={cn("size-1.5 shrink-0 rounded-full", span.status === "error" ? "bg-fail" : span.kind === "llm" ? "bg-accent" : "bg-muted")}
                  />
                  <span className={cn("truncate", span.status === "error" ? "text-fail" : "text-fg")}>
                    {toolLabel(span.name)}
                    {span.status === "error" && " · Error"}
                    {span.attrs.held === true && " · Held"}
                  </span>
                </span>
                <span className="text-right text-muted">{span.duration_ms === null ? "…" : formatDuration(span.duration_ms)}</span>
                <span className="relative col-span-2 h-1 rounded-full bg-raised" aria-hidden="true">
                  <span className={cn("absolute inset-y-0 rounded-full", bar)} style={{ left: `${Math.min(100 - width, left)}%`, width: `${width}%` }} />
                </span>
              </button>
            </li>
          );
        })}
        {!visible.length ? <li className="p-4 text-sm text-muted">No {filter.toLowerCase()} spans.</li> : null}
      </ol>
    </div>
  );

  const detail = current ? <SpanDetail span={current} auditHref={auditHref} /> : null;

  return (
    <div className="overflow-hidden rounded-md border border-line bg-surface">
      <div className="hidden h-[36rem] lg:block">
        <ResizablePanelGroup orientation="horizontal">
          <ResizablePanel defaultSize="42%" minSize="25%">
            {list}
          </ResizablePanel>
          <ResizableHandle withHandle className="bg-line" />
          <ResizablePanel defaultSize="58%" minSize="30%">
            <div className="h-full overflow-y-auto">{detail}</div>
          </ResizablePanel>
        </ResizablePanelGroup>
      </div>
      <div className="lg:hidden">
        <div className="max-h-96 overflow-y-auto">{list}</div>
        <div className="border-t border-line">{detail}</div>
      </div>
    </div>
  );
}

function SpanDetail({ span, auditHref }: { span: Span; auditHref: string | null }) {
  const conduit = span.attrs.source === "conduit";
  return (
    <section aria-label={`Span ${toolLabel(span.name)}`} className="flex flex-col gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className={cn("font-mono text-sm wrap-anywhere", span.status === "error" ? "text-fail" : "text-fg")}>{toolLabel(span.name)}</h3>
        <CopySpanLink id={span.id} />
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted">
        <span>Status <code className="text-fg">{span.status}</code></span>
        <span>Start <code className="text-fg">+{formatDuration(span.offset_ms)}</code></span>
        <span>Duration <code className="text-fg">{span.duration_ms === null ? "running" : formatDuration(span.duration_ms)}</code></span>
        {span.kind === "llm" && <span>Cost <code className="text-fg">{formatCost(span.cost_usd)}</code></span>}
        {span.input_tokens !== null && (
          <span>{formatCount(span.input_tokens)} input tokens · {formatCount(span.output_tokens ?? 0)} output tokens</span>
        )}
        {typeof span.attrs.approval === "string" && <span>Approval <code className="text-fg">{span.attrs.approval}</code></span>}
        {conduit && <span>Via <code className="text-fg">Conduit</code>{span.attrs.case_replay === true ? " · replayed from the case" : ""}</span>}
        {typeof span.attrs.conduit_decision === "string" && <span>Conduit <code className="text-fg">{span.attrs.conduit_decision}</code></span>}
        {typeof span.attrs.latency_ms === "number" && <span>Round trip <code className="text-fg">{formatDuration(span.attrs.latency_ms)}</code></span>}
        {typeof span.attrs.call_id === "string" && <span>Call <code className="text-fg">{span.attrs.call_id}</code></span>}
        {typeof span.attrs.audit_id === "number" && (
          <span>
            Audit <code className="text-fg">#{span.attrs.audit_id}</code>
            {auditHref ? (
              <>
                {" "}
                <a href={auditHref} target="_blank" rel="noreferrer" className="text-accent underline-offset-4 hover:underline">
                  open
                </a>
              </>
            ) : null}
          </span>
        )}
        {typeof span.attrs.model_ref === "string" && <span>Model <code className="text-fg">{span.attrs.model_ref}</code></span>}
        {typeof span.attrs.key_scope === "string" && (
          <span>Key <code className="text-fg">{keyScopeLabel(span.attrs.key_scope) ?? span.attrs.key_scope}</code></span>
        )}
        {typeof span.attrs.error_code === "string" && (
          <span>
            Error <code className="text-fail">{span.attrs.error_code}</code>
            {runErrorInfo(span.attrs.error_code) ? ` · ${runErrorInfo(span.attrs.error_code)?.title}` : ""}
          </span>
        )}
        {typeof span.attrs.ttft_ms === "number" && <span>First token <code className="text-fg">{formatDuration(span.attrs.ttft_ms)}</code></span>}
      </div>
      <Payload label="Input" value={span.input} />
      <Payload label="Output" value={span.output} />
      {Object.keys(span.attrs).length > 0 ? <Payload label="Attributes" value={span.attrs} /> : null}
    </section>
  );
}

/** Copies this page's URL with `#span-<id>`, so the link opens on this span. */
function CopySpanLink({ id }: { id: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state !== "copied") return;
    const timer = window.setTimeout(() => setState("idle"), 2000);
    return () => window.clearTimeout(timer);
  }, [state]);
  return (
    <>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(`${window.location.origin}${window.location.pathname}#span-${id}`);
            setState("copied");
          } catch {
            setState("failed");
          }
        }}
      >
        <Link2 aria-hidden="true" />
        {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy link"}
      </Button>
      <span role="status" className="sr-only">
        {state === "copied" ? "Copied a link to this span." : state === "failed" ? "Couldn't copy the link." : ""}
      </span>
    </>
  );
}

/** A span payload: pretty JSON (or the text itself), wrapped or raw, with Copy. */
export function Payload({ label, value }: { label: string; value: unknown }) {
  const [wrap, setWrap] = useState(true);
  const [raw, setRaw] = useState(false);
  const empty = value === null || value === undefined;
  const text = empty ? "" : typeof value === "string" && !raw ? value : JSON.stringify(value, null, raw ? 0 : 2);
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted">{label}</p>
        {empty ? null : (
          <div className="flex items-center gap-1">
            <Button type="button" size="sm" variant="ghost" aria-pressed={!wrap} onClick={() => setWrap(!wrap)}>
              {wrap ? "No wrap" : "Wrap"}
            </Button>
            <Button type="button" size="sm" variant="ghost" aria-pressed={raw} onClick={() => setRaw(!raw)}>
              {raw ? "Pretty" : "Raw"}
            </Button>
            <CopyButton text={text} label={`${label.toLowerCase()} payload`} />
          </div>
        )}
      </div>
      <pre
        tabIndex={0}
        className={cn(
          "max-h-96 overflow-auto rounded-md border border-line bg-bg/60 p-3 font-mono text-xs leading-relaxed text-fg",
          wrap ? "whitespace-pre-wrap wrap-anywhere" : "whitespace-pre",
        )}
      >
        {empty ? "—" : text}
      </pre>
    </div>
  );
}
