# Tracebase design system

Landing page and tokens for `web/`. Kit pages (login, onboarding, `/app`, legal, 404) consume the same tokens through a small contract, listed at the end.

## Concept: the flight recorder

Tracebase records what an agent did and refuses to ship the version that got worse. The page is a dark console where light means *a recorded fact*:

- The canvas is near-black with a cold cast; structure is hairlines and dashed rails framing the content column, with crosshairs where a section rule meets a rail.
- Light is drawn in code as ordered-dither dot fields (Maritime-style): a line, an upright edge, a beam. No photographs.
- The visuals are the product: a full Tracebase app window (trace waterfall + gate verdict), a prompt diff, gate output and the status table, all drawn in code.

## Tokens (`web/app/globals.css`, Tailwind 4 `@theme`)

Default Tailwind colours, radii and type sizes are cleared, so components can only use these.

| Token | Value | Use |
| --- | --- | --- |
| `bg` | `#060709` | Page canvas; near-black with a cold cast |
| `surface` / `raised` | `#0c0e11` / `#121519` | App window, cards / hovered or nested chrome |
| `line` / `line-strong` | `#1f2329` / `#30353d` | Hairlines, rails / crosshairs, control borders |
| `fg` | `#eceef1` | Text |
| `muted` / `dim` | `#8f96a0` / `#767d88` | Secondary text (6.6:1) / labels, the grey half of headlines (4.8:1) |
| `accent` / `on-accent` | `#8ad8ff` / `#03131c` | Ice blue, the colour of the dithered light. Primary CTA, LLM spans, focus |
| `pass` / `fail` | `#4fd58a` / `#ff665c` | Verdict semantics only (PASS/FAIL chips, eval cells, forbidden span). Never decoration |
| `danger` | `= fail` | Form and auth errors (kit contract) |

Radii: `xs 4` `sm 6` `md 10` `lg 14` `xl 20` px. Type scale: `2xs 11` (app chrome) and the kit scale `xs 12 · sm 14 · base 16 · lg 20 · xl 28 · 2xl 40 · 3xl 56`.

## Type

- **Host Grotesk** for UI, body and display. Display (`.display`): weight 400, tracking `-0.045em`, line-height 1.02, balanced. The hero and the closing CTA are **two-tone** (first line `fg`, second `.tone` in `dim`); every other section heading is single-tone `fg`, and all section headings share one size.
- **Geist Mono** for every recorded value: ids, spans, durations, tokens, costs, commands. Tabular numerals always.
- Mono micro-labels (`.cmd`) read as a shell command (`$ tracebase gate --explain v7`), never as an eyebrow chip.

## Backgrounds and what they mean

No photographs. Every visual is drawn in code (`components/landing/Dither.tsx`, an ordered-dither dot field on a canvas, Maritime-style), plus a faint 64px engineering grid behind the hero (`.grid-bg`).

| Variant | Drawing | Meaning | Where |
| --- | --- | --- | --- |
| horizon | one line of light across the dark | **a trace** | Hero, under the app window; a highlight travels along it |
| pane | an upright edge of light on a floor, a block held on the near side | **the gate** (v7 held, v6 live) | Beside the 	racebase gate --explain terminal |
| eam | a cone of light onto a floor | **promote / ship** | Closing CTA |

Code-like blocks are real chrome, never a card with a mono header: PromptEditor (file tabs, line numbers, diff gutter, status bar) and Terminal (title bar, prompt, aligned CLI output).

## Components

- `AppWindow` + `TraceWaterfall`: sidebar (project nav, live/candidate pointers), run header with stats, nested span waterfall with timeline bars, selected-span detail, gate verdict rail. Phones get a simplified single-column variant.
- `Comparison`: a prompt diff (`v6 → v7`) above a Without / With table of the same agent.
- `Loop`: sticky two-tone heading on the left; an ordered rail of six steps, each with a real artifact (run id, case id, version pointer, eval cells, FAIL chip) on the right.
- `GateSection`: `tracebase gate --explain` transcript in a `Terminal` beside the dithered gate (`Dither variant="pane"`).
- `FinalCta`, `SiteHeader` (sticky, translucent), `BuiltOn` (wordmarks + role, no logos), `ButtonLink`, `VerdictChip`, `Section` / `SectionHeading` (band with rails + crosshairs).

## Motion

CSS only. Defaults are the final state, so reduced motion and unsupported browsers see the finished page.

- Load: hero copy rises, waterfall bars draw in (`animate-rise`, `animate-draw`, staggered via `--d`).
- Loop: a highlight travels along the hero horizon every 7 s.
- Scroll (`animation-timeline: view()`, guarded by `@supports`): sections focus in (`.reveal`), the loop rail fills (`.rail-fill`), eval cells sweep (`.sweep`).
- `prefers-reduced-motion: reduce` disables all of it.

## Honesty rules

- Sample run data is labelled ("Sample run", footer note). No customer logos, testimonials, user counts or invented metrics.
- No build-plan language on the landing page (no days, no STATUS.md, no internal milestones).

## Do

- Do put real product UI where other sites put icons.
- Do keep green and red for PASS/FAIL only.
- Do draw visuals in code (dither fields, grids); never use stock or AI photography.

## Don't

- Don't add a second accent hue, gradient text, icon tile grids or cards inside cards.
- Don't use generic CTA copy; the primary action is "Run the demo".
- Don't publish a number that wasn't measured.

## Kit contract (do not break)

Kit pages use only `bg, surface, line, muted, fg, accent, on-accent, danger`, `font-sans`, `font-mono`, `rounded-sm`, `rounded-md` and `text-xs … text-3xl`. Keep these names defined.
