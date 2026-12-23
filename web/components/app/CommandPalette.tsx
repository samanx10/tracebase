"use client";

import { Bot, FlaskConical, Hash, Navigation, Search, Settings } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore, useTransition } from "react";

import { loadPaletteData, type PaletteData } from "@/app/app/palette-actions";
import { EvalStatus, RunStatus } from "@/components/app/StatusBadge";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command";
import { Kbd, KbdGroup } from "@/components/ui/kbd";
import { Spinner } from "@/components/ui/spinner";
import { formatRelative } from "@/lib/format";
import { type Chord, chordStep, isTypingTarget, NAVIGATION, SETTINGS } from "@/lib/palette";

type Props = {
  /** The project's agents, already loaded by the shell. */
  agents: { id: string; name: string; live_version: number | null }[];
};

const subscribeNever = () => () => {};
const isApple = () => /Mac|iPhone|iPad/.test(navigator.platform);

/**
 * Ctrl+K (Cmd+K on a Mac) opens a search over pages, agents, recent runs, evals and
 * settings; "g" then o, r, m or s jumps to Overview, Runs, Metrics or Settings. The
 * trigger button in the page bar is hidden on touch screens, which have no keyboard.
 */
export function CommandPalette({ agents }: Props) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [loaded, setLoaded] = useState<{ data: PaletteData; at: number } | null>(null);
  const [loading, startLoading] = useTransition();
  const chord = useRef<Chord>(null);
  const apple = useSyncExternalStore(subscribeNever, isApple, () => false);

  function show() {
    setOpen(true);
    // Fresh runs and evals each time it opens; pages and agents show at once.
    startLoading(async () => {
      const data = await loadPaletteData();
      setLoaded({ data, at: Date.now() });
    });
  }

  function go(href: string) {
    setOpen(false);
    router.push(href);
  }

  // Keep the latest handlers for the one listener below.
  const handlers = useRef({ show, go, open });
  useEffect(() => {
    handlers.current = { show, go, open };
  });

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const { show, go, open } = handlers.current;
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (open) setOpen(false);
        else show();
        return;
      }
      if (open || event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      if (isTypingTarget(event.target as HTMLElement | null)) {
        chord.current = null;
        return;
      }
      const step = chordStep(chord.current, event.key, event.timeStamp);
      chord.current = step.chord;
      if (step.href) {
        event.preventDefault();
        go(step.href);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const data = loaded?.data ?? null;
  const now = loaded?.at ?? 0;
  const recent = data && !("error" in data) ? data : null;

  return (
    <>
      <button
        type="button"
        onClick={show}
        aria-keyshortcuts={apple ? "Meta+K" : "Control+K"}
        className="inline-flex h-8 shrink-0 items-center gap-2 rounded-sm border border-line px-2.5 text-13 text-muted transition-colors hover:border-line-strong hover:text-fg focus-visible:outline-2 focus-visible:outline-accent pointer-coarse:hidden"
      >
        <Search aria-hidden="true" className="size-3.5" />
        <span className="hidden md:inline">Search</span>
        <span className="sr-only md:hidden">Search</span>
        <KbdGroup className="hidden md:inline-flex">
          <Kbd>{apple ? "⌘" : "Ctrl"}</Kbd>
          <Kbd>K</Kbd>
        </KbdGroup>
      </button>

      <CommandDialog
        open={open}
        onOpenChange={setOpen}
        title="Search Tracebase"
        description="Go to a page, agent, run, eval or setting"
        className="top-[20%] translate-y-0 sm:max-w-xl"
      >
        <CommandInput placeholder="Search pages, agents, runs, evals and settings" />
        <CommandList className="max-h-[min(26rem,60vh)]">
          <CommandEmpty>Nothing matches.</CommandEmpty>

          <CommandGroup heading="Go to">
            {NAVIGATION.map((link) => (
              <CommandItem key={link.href} value={`go ${link.label}`} keywords={link.keywords} onSelect={() => go(link.href)}>
                <Navigation aria-hidden="true" />
                {link.label}
                {link.shortcut ? <CommandShortcut>{link.shortcut}</CommandShortcut> : null}
              </CommandItem>
            ))}
          </CommandGroup>

          {agents.length ? (
            <CommandGroup heading="Agents">
              {agents.map((agent) => (
                <CommandItem
                  key={agent.id}
                  value={`agent ${agent.name} ${agent.id}`}
                  onSelect={() => go(`/app/agents/${agent.id}`)}
                >
                  <Bot aria-hidden="true" />
                  <span className="truncate">{agent.name}</span>
                  {agent.live_version ? <CommandShortcut>v{agent.live_version}</CommandShortcut> : null}
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}

          {recent?.runs.length ? (
            <CommandGroup heading="Recent runs">
              {recent.runs.map((run) => (
                <CommandItem
                  key={run.id}
                  value={`run ${run.agent_name} ${run.status} ${run.id}`}
                  onSelect={() => go(`/app/runs/${run.id}`)}
                >
                  <Hash aria-hidden="true" />
                  <span className="truncate">
                    {run.agent_name} <span className="text-dim">v{run.version}</span>
                  </span>
                  <RunStatus status={run.status} className="ml-auto text-xs" />
                  <span className="w-16 shrink-0 text-right text-xs text-dim">{formatRelative(run.created_at, now)}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}

          {recent?.evals.length ? (
            <CommandGroup heading="Evals">
              {recent.evals.map((ev) => (
                <CommandItem
                  key={ev.id}
                  value={`eval ${ev.agent_name} v${ev.candidate_version} ${ev.verdict ?? ev.status} ${ev.id}`}
                  onSelect={() => go(`/app/evals/${ev.id}`)}
                >
                  <FlaskConical aria-hidden="true" />
                  <span className="truncate">
                    {ev.agent_name}{" "}
                    <span className="text-dim">
                      v{ev.candidate_version} against v{ev.baseline_version}
                    </span>
                  </span>
                  <span className="ml-auto">
                    <EvalStatus status={ev.status} verdict={ev.verdict} />
                  </span>
                  <span className="w-16 shrink-0 text-right text-xs text-dim">{formatRelative(ev.created_at, now)}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}

          {loading && !recent ? (
            <div role="status" className="flex items-center gap-2 px-4 py-3 text-xs text-muted">
              <Spinner className="size-3.5" />
              Loading recent runs and evals
            </div>
          ) : null}
          {data && "error" in data ? (
            <p role="status" className="px-4 py-3 text-xs text-muted">
              Recent runs and evals couldn&apos;t load: {data.error}
            </p>
          ) : null}

          <CommandSeparator />
          <CommandGroup heading="Settings">
            {SETTINGS.map((link) => (
              <CommandItem key={link.href} value={`settings ${link.label}`} keywords={link.keywords} onSelect={() => go(link.href)}>
                <Settings aria-hidden="true" />
                {link.label}
              </CommandItem>
            ))}
          </CommandGroup>
        </CommandList>
      </CommandDialog>
    </>
  );
}
