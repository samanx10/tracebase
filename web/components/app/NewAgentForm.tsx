"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { startTransition, useActionState, useId, useState } from "react";

import { createAgent } from "@/app/app/agents/actions";
import type { ActionState } from "@/app/app/run-actions";
import { ModelPicker, ToolPicker } from "@/components/app/VersionForm";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ToolsResponse } from "@/lib/conduit";
import { plural } from "@/lib/format";
import { type ProvidersResponse, settingsHref } from "@/lib/models";
import { type AgentTemplate, defaultModel, nextSlug, PRESET_LABEL, slugify } from "@/lib/templates";
import { cn } from "@/lib/utils";

type Props = {
  templates: AgentTemplate[];
  providers: ProvidersResponse | null;
  tools: ToolsResponse | null;
  /** Slugs already used in this workspace, to preview the short name the API will pick. */
  takenSlugs: string[];
  /** From "Try it" in Settings: start on this provider when it's usable. */
  preferredProvider?: string | null;
  initialTemplate?: string | null;
};

/**
 * "New agent" (A8). A template fills the first version (prompt, tools, output contract)
 * and the run form's sample; the person names it and picks the model. The prompt is
 * edited afterwards as a new version, where the diff and drafts live.
 */
export function NewAgentForm({ templates, providers, tools, takenSlugs, preferredProvider, initialTemplate }: Props) {
  const [state, action, pending] = useActionState<ActionState, FormData>(createAgent, { error: null });
  const [slug, setSlug] = useState(
    templates.find((t) => t.slug === initialTemplate)?.slug ?? templates[0]?.slug ?? "",
  );
  const template = templates.find((t) => t.slug === slug) ?? templates[0];
  const [name, setName] = useState(template?.name ?? "");
  const [named, setNamed] = useState(false);
  const id = useId();
  if (!template) return <p className="text-sm text-danger">No templates are available. Reload the page.</p>;
  const shortName = nextSlug(slugify(name || template.name), takenSlugs);
  const conduitMissing = template.needs_conduit && !tools?.conduit.connected;

  return (
    <form
      className="flex flex-col gap-8"
      onSubmit={(event) => {
        event.preventDefault();
        if (pending) return;
        const data = new FormData(event.currentTarget);
        startTransition(() => action(data));
      }}
    >
      <fieldset className="flex flex-col gap-3">
        <legend className="mb-3 text-sm font-medium text-fg">Start from</legend>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {templates.map((t) => {
            const checked = t.slug === template.slug;
            return (
              <label
                key={t.slug}
                className={cn(
                  "relative flex cursor-pointer flex-col gap-2 rounded-md border border-line-strong bg-surface p-4 text-sm transition-colors hover:bg-raised has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-accent",
                  checked && "border-accent bg-raised",
                )}
              >
                <input
                  type="radio"
                  name="template"
                  value={t.slug}
                  checked={checked}
                  onChange={() => {
                    setSlug(t.slug);
                    if (!named) setName(t.name);
                  }}
                  className="sr-only"
                />
                <span className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-fg">{t.name}</span>
                  <span className="font-mono text-xs text-muted">
                    {PRESET_LABEL[t.output_schema?.preset ?? "triage"]}
                  </span>
                </span>
                <span className="text-13 text-muted">{t.description}</span>
                <span className="mt-auto font-mono text-xs text-dim">
                  {t.tools.length ? t.tools.join(", ") : "No tools"}
                  {t.starter_case_count ? ` · ${plural(t.starter_case_count, "starter case")}` : ""}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      {conduitMissing ? (
        <p role="status" className="rounded-sm border border-warn/40 p-3 text-13 text-warn">
          This template uses Conduit tools, and this workspace isn&apos;t connected to Conduit yet. Creating it
          will fail until you{" "}
          <Link href={settingsHref("conduit")} className="text-accent underline-offset-4 hover:underline">
            connect Conduit in Settings
          </Link>
          .
        </p>
      ) : null}

      <div className="flex max-w-xl flex-col gap-2">
        <Label htmlFor={`${id}-name`}>Name</Label>
        <Input
          id={`${id}-name`}
          name="name"
          required
          maxLength={80}
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            setNamed(true);
          }}
          aria-describedby={`${id}-slug`}
          className="border-line-strong bg-bg/60"
        />
        <p id={`${id}-slug`} className="text-xs text-muted">
          Short name <code className="font-mono text-fg">{shortName}</code>, used in exports and the API.
        </p>
      </div>

      <div className="flex flex-col gap-6 border-t border-line pt-6">
        <ModelPicker key={`model-${template.slug}`} base={defaultModel(template, providers, preferredProvider)} providers={providers} />
        <ToolPicker key={`tools-${template.slug}`} base={template.tools} tools={tools} />
        {template.starter_case_count ? (
          <Label className="flex items-center gap-2 font-normal">
            <Checkbox name="starterCases" defaultChecked />
            Add {plural(template.starter_case_count, "starter case")}, so the first eval can run straight away
          </Label>
        ) : (
          <input type="hidden" name="starterCases" value="" />
        )}
        <p className="max-w-2xl text-13 text-muted">
          The template&apos;s prompt becomes v1. Edit it afterwards with <span className="text-fg">New version</span>:
          each change is saved as a version you can try, eval against live and promote.
        </p>
      </div>

      <div role="alert" className="text-sm text-danger empty:hidden">
        {state.error}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" size="lg" disabled={pending}>
          {pending ? "Creating…" : "Create agent"}
          <ArrowRight />
        </Button>
        <Button asChild variant="ghost" size="lg">
          <Link href="/app">Cancel</Link>
        </Button>
      </div>
    </form>
  );
}
