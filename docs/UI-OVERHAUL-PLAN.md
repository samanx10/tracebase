# Tracebase app UI overhaul plan

Scope: every signed-in screen under `/app/**` in `web/`. Plan only; no code has been changed.
Written 2026-12-01 against the app running at `http://localhost:3002` (demo session, sample agent, 2 runs, 4 versions, 2 evals) and the code in `web/`.

When this plan is implemented it replaces `D:\chat\APP-UI-GUIDE.md` for Tracebase. That guide is shared with Conduit, so whether Conduit follows is a separate decision (section 10).

## Contents

1. Diagnosis
2. Direction
3. Design system spec
4. App shell
5. Component specs
6. Page-by-page redesign
7. Interaction details
8. Implementation plan
9. Do-not-do list
10. Open decisions and what was not verified

---

## 0. The short version

- The current UI is a landing page wearing a dashboard costume: marketing headlines, explanatory blurbs and decorative chrome take the space that data should have. At 1366x600 the Overview shows four numbers and no rows above the fold; the trace, which is the product, is the last thing on its page.
- New direction, named **Instrument**: flat, dense, border-defined, keyboard-first. It borrows the grey ladder and type discipline from Vercel Geist, row density and command palette from Linear, and the split trace viewer from Braintrust and Langfuse.
- Three structural changes do most of the work: (a) a flush sidebar plus a per-page bar with breadcrumb and actions, replacing the inset panel and two-tone headers; (b) a full-height split-pane run page (span tree left, span detail right); (c) agent pages split into URL tabs with a full-page "new version" editor that shows a live diff against the live version.
- One signature element that is on-brand and honest: the **run tape**, a strip of one cell per recorded run, coloured by outcome. It needs no new API.
- New dependencies: `cmdk`, `sonner`, `react-resizable-panels`, `diff`, Geist Sans (font). Recharts only later, when a time-series endpoint exists.
- Ten API gaps are listed in section 8.9. Nothing in phases 1 to 7 depends on them.

---

## 1. Diagnosis

Observed in the browser at 1366x600 (the actual viewport of the machine it runs on) and in the code. The "New version" dialog and an expanded span were reviewed from code only; the screenshots of those two states did not capture.

### 1.1 Problems on every screen

| # | Problem | Evidence | Why it reads as generic |
| --- | --- | --- | --- |
| 1 | Landing-page voice inside a tool | Two-tone 28px headlines on every page: "Welcome to the demo. / Every step recorded.", "Metrics. / By version, from real traffic.", "v2 against live v1. / The gate blocked it." (`PageParts.tsx` `PageHeader`) | Tools state where you are and what the object is. Slogans belong on `/`. |
| 2 | The page header eats the fold | Overview: badge + headline + paragraph + stat strip = 400px before the first control. At 600px tall, zero rows of data are visible | Vercel, Linear and Supabase all put the first row of real data within about 120px of the top |
| 3 | The "section row" layout wastes 28% of the width | `Section` uses `lg:grid-cols-[15rem_minmax(0,1fr)]`: a 240px column plus 40px gap holding a title and a blurb, on every section. Tables get 725px of a 1005px column | Documentation is displayed permanently beside the data it documents. It is the same layout as a settings page, used for everything |
| 4 | Every page is the same page | Header, 4-up stat strip, then section rows. Overview, Run, Eval and Metrics are indistinguishable at a glance | No screen is shaped around its own job |
| 5 | The shell has chrome but no function | A rounded inset panel with a margin and a drop shadow; a 48px top bar whose only content is "Press Ctrl B to toggle the sidebar"; a sidebar with three links | Decoration where navigation, search and context should be |
| 6 | Three surface colours nobody can tell apart | `bg #060709`, `surface #0c0e11`, `raised #121519`, plus `card` as a 65% mix of two of them. Borders `#1f2329` on those are nearly invisible | Hierarchy is supposed to come from these steps and they are 2 to 3% apart in lightness |
| 7 | The rim button | Glossy blue gradient, brushed-metal rim, coloured glow (`.rim-button` in `globals.css`) | The only skeuomorphic object in a flat UI. It looks imported from another design system, because it was |
| 8 | Mono everywhere | Table bodies are `font-mono text-xs` throughout; stats are mono; badges are uppercase mono | When everything is mono, mono stops meaning "this is an id or code". It also reads as terminal cosplay |
| 9 | Status badges shout | Border + tinted fill + dot + UPPERCASE + letter-spacing for one bit of information. "LIVE" appears three times on the agent page (eyebrow, headline, table row) | Vercel and Linear use a dot and a word |
| 10 | Bubble radii | Cards at 14px and 20px, inputs at 10px, tables wrapped in a tinted rounded card | Large radii plus tinted fills is the default shadcn-template look |
| 11 | Rows carry no identity | `RunsTable` shows run id, status, version, duration, tokens, cost. No time, no ticket text. Two runs of the same agent are distinguishable only by a hex id | The most useful columns (when, what was asked) are missing |
| 12 | Number formatting | `$0.00000` (five decimals, always), `220 ms` vs `2.20 s`, "1 cases" | Unformatted numbers look unconsidered |
| 13 | No keyboard, no search, no copy | No command palette, no shortcut other than the sidebar toggle, ids cannot be copied, no in-trace search | The references are all keyboard-first |
| 14 | Skeletons do not match the layout | Four generic bars per page (`PageSkeleton`), so content jumps when it streams in | Layout shift on every navigation |
| 15 | Internal build language in the UI | Eval page: "Day 3 gate: one scorer (category match), one trial per case." | Breaks DESIGN.md's own rule against build-plan language |

### 1.2 Screen by screen

**Overview (`/app`, `WorkspaceHome.tsx`)**
- The page greets instead of reporting. Nothing says whether the live version is healthy or whether a candidate is waiting for an eval.
- The stat strip has no context: no comparison, no link, no time control. "Succeeded 100%" over 2 runs is presented with the same weight as it would be over 20,000.
- The agent card is mostly a 96px textarea prefilled with a sample ticket. The primary action of the product is buried inside a card inside a section row.
- "Versions and evals" is an outline button with an arrow doing a link's job.
- Recent runs: no time column, no ticket preview, 47px rows.

**Run detail (`/app/runs/[id]`)**
- Order on the page: header, stat strip, input and answer cards, "Keep as a test", then the trace. The trace starts about 850px down. It is the reason the page exists.
- The trace is an accordion (`<details>`). Opening a span pushes every other span down, so you lose the waterfall while reading a payload. There is no selected state, no keyboard movement, no deep link to a span.
- The waterfall has no time axis and no ticks. `agent.run` and `tool.*` bars are the same grey.
- Payloads are raw `<pre>` blocks: no copy, no collapse, no wrap toggle, no line numbers.
- The header says 220 ms; the root span says 182 ms. The gap is unexplained. (The run's duration is `finished_at - started_at`; the root span is narrower.)
- The Ticket and Result cards are forced to equal height, leaving a large empty area under the ticket.
- "Keep as a test" takes a full section row for one select and one button.

**Agent detail (`/app/agents/[id]`)**
- Four unrelated tables stacked on one scroll (versions, evals, cases, history) with no way to jump between them.
- The versions table does not say which versions have been evaluated, passed or failed. You must cross-reference the evals table by eye.
- A column of identical "Eval against live" outline buttons. Rows are 57px tall because of them.
- Cases show one truncated line with the full text hidden in a `title` attribute.
- "Live history" switches to a different visual language (timeline dots) for two rows of data.
- The current live prompt, the thing a version actually is, is not visible anywhere on the page. You can only see it by opening the "New version" dialog.

**New version (dialog in `VersionForm.tsx`)**
- A prompt editor in a 672px modal with a 12-row textarea. No diff against the live version, no line numbers, no indication of what changed before saving.
- Model is a free-text input validated by a regex pattern.
- After saving, the user has to find the new row and click "Eval against live". The loop is three steps where it should be one.

**Eval detail (`/app/evals/[id]`)**
- The verdict is the most important fact on the page. It is rendered as a small badge at the far right and as dim grey text ("The gate blocked it.").
- Gate reasons sit in a card with keycap-styled numbers. One reason is truncated mid-word with an ellipsis.
- The page never shows what changed between the two versions, so it cannot answer "why did it fail?".
- The per-case table cannot be filtered to regressions, and opening a cell navigates away from the eval.

**Metrics (`/app/metrics`)**
- A page called Metrics with no chart. It is the Overview's stat strip plus one table.
- The time window control is styled as a recessed physical switch, a third control style on top of buttons and tabs.

**Empty, loading and error states**
- Empty: a dashed 14px-radius box with a keycap icon. Some empties are a bare sentence ("No runs yet. Start one above.").
- Error: a red sentence. The API-down card prints a developer command (`uv run python -m app.serve`) to every user.
- Loading: generic bars (see problem 14).

---

## 2. Direction

### 2.1 The chosen language: Instrument

Tracebase is a flight recorder. An instrument is read at a glance, is dense, and shows only what was measured. That gives four rules that drive every decision below.

1. **Data first.** The first row of real data is within 112px of the top of the viewport on every page.
2. **Borders, not boxes.** Structure is 1px lines on a single canvas. Fills are reserved for hover, selection and floating surfaces.
3. **Light means a recorded fact.** The ice-blue accent is used only for things that are live or selected: running spans, the live version, focus, selection, links. It is never a button fill. Green and red remain outcome-only.
4. **Every screen has its own shape.** List pages are tables with a toolbar. The run page is a split-pane workspace. The eval page is a verdict followed by a comparison grid. They do not share a template beyond the page bar.

### 2.2 What is borrowed, and from where

| Reference | What is taken | Where it lands |
| --- | --- | --- |
| **Vercel / Geist** (vercel.com/geist) | A ten-step grey ladder where each step has one role (component bg, hover, active, border, hover border, secondary text, primary text). Radii of 6px for surfaces and 12px for floating ones. Geist Sans at 14 and 13px with a tabular 13px label for numbers. High-contrast neutral primary button | Section 3 tokens, type scale, buttons |
| **Vercel dashboard** (navigation redesign, default since 2026-02-26) | Horizontal tabs moved into a resizable, hideable sidebar; the same items at team and project level | Section 4: sidebar, not a top-tab bar |
| **Vercel Logs traces** (2026-07-10) | Two views of one trace: a tree (hierarchy) and a waterfall (one chronological axis) | Run page: Tree and Timeline toggle |
| **Linear** (linear.app/now/how-we-redesigned-the-linear-ui) | Themes generated from a few variables instead of ~100; strict vertical and horizontal alignment of labels, icons and buttons in sidebar and headers; reduced chrome; command palette and single-key shortcuts | Token ladder, 32px rows in the sidebar, section 7 shortcuts |
| **Braintrust** (docs: observe/examine-traces) | Trace panel = outline on the left (Tree / Timeline tabs) and a main pane on the right with tabs; type icon per span; inline metrics per row (duration, tokens, cost); find-in-trace scoped to span or trace; Raw tab with Pretty/JSON switch; side-by-side diff for experiment comparison; `Shift+F` fullscreen | Run page layout, span detail tabs, eval comparison |
| **Langfuse** (changelogs 2025-03-19, 2025-03-21, 2026-08-28) | Tree/timeline with metric parity between the two; show/hide metrics; table "peek" panel that previews a row without leaving the table; timeline that fits the whole trace on screen | Run page, peek sheet on Runs and Eval tables |
| **Supabase design system** (supabase.com/design-system, UI patterns) | Dense views (logs, tables, editors) get the full viewport and compact chrome with no page-header meta; tabs must change the URL; empty states for data lists match the list's layout | Page widths, URL tabs on the agent page, table empty states |
| **BoardUI** (boardui.com) | The table toolbar lives in the table's own header row (count on the left, filters and search on the right); sidebar opens with a switcher and a "Quick Search" field with a key hint; an activity grid of small cells | Table toolbar, sidebar top, the run tape |

What is deliberately **not** taken from BoardUI: its bento grid of rounded tiles, pastel status pills, and decorative charts (rings, gauges, radar). Those are the parts that make it a template. Tracebase has too few true metrics to fill a bento grid honestly.

### 2.3 Light or dark

**Dark only for this overhaul. Light is a later, optional phase.**

- The brand is a dark console; the landing page, auth pages and root layout (`colorScheme: "dark"`) are all dark.
- A second theme doubles the visual QA of every phase.
- The tokens below are semantic (role-named), so a light theme is one extra block of token values, not a redesign. Starting values are given in 3.2.

### 2.4 What stays from the brand

- Canvas hue (cold near-black), the accent `#8ad8ff`, `pass`/`fail` colours, Geist Mono for ids and code.
- The honesty rules, unchanged.
- The landing page, untouched. All new values are scoped to the app (3.1), so `/` cannot regress.

### 2.5 What changes from the brand, inside the app only

| Brand rule (DESIGN.md) | In the app | Reason |
| --- | --- | --- |
| Host Grotesk for all UI | **Geist Sans** for app UI; Host Grotesk stays on landing and auth | Host Grotesk is a display-leaning grotesk. At 12 to 13px in dense tables Geist Sans is more even, has true tabular figures, and shares metrics with Geist Mono, which is already loaded |
| Geist Mono for every recorded value | Mono for **identifiers and code** (ids, hashes, span names, model names, JSON). Measurements (durations, tokens, cost, counts) use Geist Sans with `tabular-nums` | Restores the meaning of mono; removes the terminal look |
| Accent is the primary CTA colour | Primary button is neutral (near-white on dark). Accent means live, selected or focused | Rule 3 in 2.1 |
| Two-tone display headings | None in the app | Problem 1 |
| Radii `md 10 / lg 14 / xl 20` | `6 / 8 / 12` in the app | Problem 10 |

---

## 3. Design system spec

### 3.1 How the app diverges from the landing page without touching it

Tailwind 4 utilities compile to `var(--color-*)`, `var(--radius-*)` and so on. So a scoped class can override token values for a subtree.

- Add one class, `.app`, in `globals.css` that re-declares the tokens listed below.
- Put `className="app"` on the root element rendered by `AppShell`.
- Radix portals (dialog, popover, dropdown, select, tooltip, sheet, command palette, toasts) render under `<body>`, outside that subtree. Add `app` to the content element of each of those in `components/ui/*`. Those files are only imported by `/app` code today (checked by grep), so this is safe.
- Kit contract names (`bg, surface, line, muted, fg, accent, on-accent, danger`, `rounded-sm/md`, `text-xs..3xl`, `font-sans`, `font-mono`) keep existing globally. Inside `.app` some get new values.

### 3.2 Colour tokens

Dark values are final. Light values are starting points for the later phase and must be contrast-checked then.

**Surfaces and lines**

| Token (Tailwind name) | Dark | Light (later) | Role |
| --- | --- | --- | --- |
| `bg` | `#07080a` | `#fafafb` | The one canvas. Sidebar and content share it |
| `surface` | `#0d0f12` | `#ffffff` | Inputs, code blocks, table header when sticky, panels that need to sit above the canvas |
| `raised` | `#14171b` | `#f2f3f5` | Hover fill; popover, menu and dialog background |
| `active` (new) | `#1b1f24` | `#e9ebee` | Pressed; selected row or nav item |
| `line` | `#1c2025` | `#e7e9ec` | Hairlines between rows and regions |
| `line-strong` | `#2a2f36` | `#d5d8dd` | Control borders, panel borders, table header rule |
| `line-hover` (new) | `#3b414a` | `#b9bec6` | Border of a hovered or open control |

Steps are about 3.5 to 4 L* apart, against roughly 2 today, so each layer is visible on an ordinary laptop panel.

**Text**

| Token | Dark | Light (later) | Role | Contrast on `bg` (dark) |
| --- | --- | --- | --- | --- |
| `fg` | `#edeff2` | `#0d0f12` | Primary text, primary numbers | about 17:1 |
| `muted` | `#a0a7b1` | `#555c66` | Secondary text, table body secondary columns | about 8:1 |
| `dim` | `#767d88` | `#737a85` | Labels, column headers, placeholders, meta. 12px and up only | about 4.8:1 |
| `faint` (new) | `#4a5059` | `#b4b9c1` | Non-text only: disabled icons, chart gridlines, indent guides | not for text |

`muted` moves from `#8f96a0` to `#a0a7b1` inside the app because secondary text is now 13px, not 14px.

**Accent and semantics**

| Token | Dark | Light (later) | Role |
| --- | --- | --- | --- |
| `accent` | `#8ad8ff` | `#0b78b3` | Live, running, selected, focus ring, links, LLM spans, primary chart series |
| `accent-soft` (new) | `rgb(138 216 255 / 0.10)` | `rgb(11 120 179 / 0.08)` | Selected row fill, running badge fill |
| `accent-line` (new) | `rgb(138 216 255 / 0.32)` | `rgb(11 120 179 / 0.30)` | Selected border, focus halo |
| `on-accent` | `#03131c` | `#ffffff` | Text on a solid accent fill (rare) |
| `pass` | `#4fd58a` | `#178a4c` | Outcomes only: PASS, succeeded |
| `pass-soft` (new) | `rgb(79 213 138 / 0.12)` | `rgb(23 138 76 / 0.10)` | Verdict chip fill, passing cell fill |
| `fail` | `#ff665c` | `#d1382e` | Outcomes only: FAIL, failed, error span |
| `fail-soft` (new) | `rgb(255 102 92 / 0.12)` | `rgb(209 56 46 / 0.08)` | Verdict chip fill, regressed row fill |
| `warn` (new) | `#e2b34e` | `#9a6a00` | Not an outcome: stale eval, demo quota nearly used, cancelled |
| `danger` | `= fail` | `= fail` | Form errors (kit contract) |

Rules:
- Green and red never appear on a button, a chart series, a nav item or an icon that is not reporting an outcome. Destructive buttons are neutral with red text.
- No second accent hue. Span kinds are told apart by icon and by fill style, not by a rainbow (5.13).
- No gradients anywhere in the app.

**shadcn variable mapping (inside `.app`)**

| shadcn | Maps to |
| --- | --- |
| `background` / `foreground` | `bg` / `fg` |
| `card` / `card-foreground` | `bg` / `fg` (cards are borders, not fills) |
| `popover` / `popover-foreground` | `raised` / `fg` |
| `primary` / `primary-foreground` | `fg` / `bg` (neutral primary) |
| `secondary` / `secondary-foreground` | `raised` / `fg` |
| `muted-foreground` | `muted` |
| `destructive` | `fail` |
| `border` | `line` |
| `input` | `line-strong` |
| `ring` | `accent` |
| `sidebar` | `bg` |
| `sidebar-foreground` | `muted` |
| `sidebar-accent` / `-foreground` | `active` / `fg` |
| `sidebar-border` | `line` |

The existing edits to copied shadcn files stay valid (`bg-muted` to `bg-raised`, `hover:bg-accent` to `hover:bg-raised`).

### 3.3 Typography

**Families**

| Variable | Family | Loaded in | Used for |
| --- | --- | --- | --- |
| `--font-app` (new) | Geist Sans (`next/font/google` `Geist`) | `app/layout.tsx`, as a third font variable | All app UI text |
| `--font-mono` | Geist Mono (already loaded) | unchanged | Ids, hashes, span names, model ids, code, JSON, keyboard hints |
| `--font-sans` | Host Grotesk | unchanged | Landing, auth, legal |

`.app { font-family: var(--font-app); font-feature-settings: "cv11", "ss01"; }` is not required; default Geist features are fine. Do set `font-variant-numeric: tabular-nums` on `.app` table cells and stat values.

**Scale (app)**

| Role | Tailwind class | Size / line-height | Weight | Tracking | Colour |
| --- | --- | --- | --- | --- | --- |
| Page title (entity name) | `text-lg` | 20 / 28 | 600 | -0.02em | `fg` |
| Verdict display | `text-xl` (app value 24 / 32) | 24 / 32 | 600 | -0.02em | `fg`, or `pass` / `fail` |
| Stat value | `text-xl` | 24 / 32 | 600, tabular | -0.02em | `fg` |
| Section / panel title | `text-sm` | 14 / 20 | 600 | -0.006em | `fg` |
| Body, form labels, buttons | `text-sm` | 14 / 20 | 400 (buttons 500) | 0 | `fg` |
| Table cell, secondary copy, menu items | `text-13` (new) | 13 / 20 | 400 | 0 | `fg` or `muted` |
| Column header, field label, meta, breadcrumb | `text-xs` | 12 / 16 | 500 | 0 | `dim` |
| Micro: badge, key hint, axis tick | `text-2xs` | 11 / 16 | 500 | 0.01em | `dim` |
| Mono inline (ids, hashes) | `font-mono text-xs` | 12 / 16 | 400 | 0 | `muted` |
| Mono block (JSON, prompt) | `font-mono text-13` | 13 / 20 | 400 | 0 | `fg` |

Rules:
- No text above 24px in the app. No weight below 400. Weights used: 400, 500, 600.
- Sentence case everywhere. Uppercase exists in exactly one place: the PASS / FAIL verdict chip.
- No letter-spaced uppercase group labels (the current sidebar "WORKSPACE", "AGENTS").

**globals.css changes**
- Add `--text-13: 0.8125rem; --text-13--line-height: 1.25rem;` to the global `@theme`.
- Inside `.app`: `--text-xl: 1.5rem; --text-xl--line-height: 2rem;` (the kit's 28px `xl` is landing-sized).
- Add `"13"` to the custom font sizes that `lib/utils.ts` registers with `tailwind-merge` (next to `2xs`).

### 3.4 Spacing, sizing and density

Base unit 4px. Allowed steps: 2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48. Nothing else.

| Thing | Value |
| --- | --- |
| Sidebar width | 232px (collapsed: 48px icon rail) |
| Page bar height | 48px |
| Page gutter | 24px desktop, 16px below 768px |
| Content max width | List and detail pages: none (fill). Form pages and settings: 720px |
| Gap between page sections | 32px |
| Panel padding | 16px; panel header 40px tall with 12px 16px padding |
| Control height | 32px default, 28px small (table row actions, toolbars), 36px large (auth, mobile) |
| Table header row | 32px |
| Table row | 36px default; 32px in peek sheets; 28px in the span tree |
| Table cell padding | 12px horizontal; 16px on the first and last column |
| Sidebar item | 32px tall, 8px horizontal padding, 8px icon-label gap |
| Icon | 16px in controls and nav; 14px inside 28px controls and table cells; `stroke-width: 1.5` |
| Touch target on coarse pointers | 40px minimum (`@media (pointer: coarse)` raises control and row heights to 40px) |

Density check: at 600px viewport height a list page shows the page bar (48), toolbar (48), header (32) and 13 rows. Today it shows 2.

### 3.5 Radii

| Token | App value | Used for |
| --- | --- | --- |
| `radius-xs` | 4px | Badges, key hints, waterfall bars, run-tape cells, checkboxes |
| `radius-sm` | 6px | Buttons, inputs, selects, menu items, nav items, tabs |
| `radius-md` | 8px | Panels, code blocks, popovers, menus, toasts |
| `radius-lg` | 12px | Dialogs, sheets (inner corners), command palette |
| `radius-xl` | not used in the app | |

Full pills (`rounded-full`) only for dots and avatars.

### 3.6 Borders, shadows, elevation

| Level | Treatment | Used for |
| --- | --- | --- |
| 0 In flow | 1px `line` dividers; panels are 1px `line-strong` with no fill and no shadow | Everything on the page |
| 1 Sticky | `surface` fill + 1px bottom `line-strong` | Page bar, table header, pane toolbars |
| 2 Floating | `raised` fill, 1px `line-strong`, shadow `0 8px 24px -8px rgb(0 0 0 / 0.6)` | Popover, dropdown, select, tooltip (tooltip: no shadow) |
| 3 Modal | `raised` fill, 1px `line-strong`, shadow `0 24px 64px -16px rgb(0 0 0 / 0.7)`; overlay `rgb(0 0 0 / 0.6)`, no blur | Dialog, sheet, command palette |

No inset highlights, no glows, no "raised key" double shadows, no card-in-card.

### 3.7 Focus

- `:focus-visible` on controls: `outline: 2px solid var(--color-accent); outline-offset: 2px`.
- Inputs: border becomes `accent`, plus `box-shadow: 0 0 0 3px var(--color-accent-line)`. No outline.
- Table rows, tree rows, menu items (roving focus): `box-shadow: inset 0 0 0 1px var(--color-accent-line)` plus `raised` fill. No outline, so rows do not jump.
- Never remove focus styles. The skip link stays.

### 3.8 Motion

| Token | Value | Used for |
| --- | --- | --- |
| `--ease-out` | `cubic-bezier(0.2, 0, 0, 1)` | Everything |
| `--dur-1` | 100ms | Hover and press colour changes |
| `--dur-2` | 160ms | Popover, menu, tooltip, toast enter (fade + 4px translate) |
| `--dur-3` | 220ms | Dialog, sheet, command palette (fade + 8px translate, or slide for sheets) |

Rules:
- No `scale()` on press. Remove `active:scale-[.97]` from `button.tsx`.
- No entrance animations on page content. Data appears when it is ready.
- One looping animation is allowed: the running indicator (a 1.2s opacity pulse on the status dot, and a moving stripe on a running span's bar).
- Exit is 60% of the enter duration.
- `prefers-reduced-motion: reduce` turns all of it off (the existing global rule stays).

---

## 4. App shell

### 4.1 Navigation model

**A flush sidebar plus a per-page bar.** No inset panel, no global top bar.

Why a sidebar and not a top bar with tabs: Vercel dropped horizontal tabs for a sidebar in February 2026; Linear, Supabase, Resend, Langfuse and Braintrust all use one. A sidebar also holds the agent list, which is the real second level of this product.

Why the page bar belongs to the page, not the shell: the breadcrumb needs server data (the agent's name, the run's id and status). If each page renders its own bar inside its own `<Suspense>`, the shell needs no `usePathname` for breadcrumbs and stays a static prerendered frame. That fits `cacheComponents`.

### 4.2 Wireframe (desktop, 1366 wide)

```
+----------------------+---------------------------------------------------------------------+
| [T] Demo workspace v |  Runs / run_118fbcf4a160 [copy]            [Re-run] [Save as case]  | 48
|----------------------|---------------------------------------------------------------------|
| [Q] Search     Ctrl K|                                                                     |
|                      |                                                                     |
| [#] Overview         |                         page content                                |
| [>] Runs             |                 (fills; page decides its own layout)                |
| [v] Evals            |                                                                     |
| [~] Metrics          |                                                                     |
|                      |                                                                     |
| Agents             + |                                                                     |
|  * IT triage      v1 |                                                                     |
|                      |                                                                     |
|                      |                                                                     |
|                      |                                                                     |
|----------------------|                                                                     |
| Demo  3 of 5 runs    |                                                                     |
| [=====-----]         |                                                                     |
| [?] Docs             |                                                                     |
| (DS) Demo session  ^ |                                                                     |
+----------------------+---------------------------------------------------------------------+
   232px                              remaining width, 1px `line` between the two
```

### 4.3 Sidebar anatomy, top to bottom

| Block | Spec |
| --- | --- |
| Workspace row | 48px tall, aligned with the page bar, bottom border `line`. 20px logo mark, workspace name (14 / 500, truncates), chevrons-up-down icon. It is a dropdown: workspace name and id (copyable), "Sign out". With one workspace it is not a switcher yet; do not fake a list |
| Search button | 32px, `surface` fill, 1px `line-strong`, placeholder "Search or jump to" in `dim`, key hint `Ctrl K` right-aligned (`Cmd K` on macOS). Opens the command palette |
| Primary nav | Overview, Runs, Evals, Metrics. 32px items, 16px icon in `dim`, label 14 / 400 in `muted`. Hover: `raised` fill, text `fg`. Active: `active` fill, text `fg` 500, icon `fg`. No accent on active nav |
| Agents group | Label "Agents" (12 / 500, `dim`, sentence case) with a `+` icon button on the right (see 6.9 for what it does). Each agent: 6px status dot, name, live version in mono 12 `dim` right-aligned (`v1`). Dot is `accent` when the agent has a live version, `faint` when it has none |
| Demo quota (demo sessions only) | "Demo, resets nightly" and a 4px meter of runs used out of 5. **Needs API** (8.9 item 6). Until then: the text only, no meter, no count |
| Footer | "Docs" external link; user row (24px avatar, name, chevron) opening a dropdown: name, email, "Keyboard shortcuts", "Sign out" |

Collapsed state (`Ctrl B`, or the toggle in the page bar on narrow screens): a 48px icon rail; labels become tooltips; the agents group collapses to a single "Agents" icon that opens a popover list. State persists in a cookie (shadcn `sidebar` already does this).

Keep `components/ui/sidebar.tsx` (shadcn). Switch from `variant="inset"` to the default variant with `collapsible="icon"` and restyle. It already handles the cookie, the mobile sheet and the keyboard toggle.

### 4.4 Page bar

One component, `PageBar`, rendered as the first child of every page. Sticky, 48px, `bg` fill, bottom border `line`, 24px horizontal padding.

| Slot | Content |
| --- | --- |
| Left | Sidebar toggle (visible below 1024px or when collapsed), then the breadcrumb. Crumbs are 13 / 400 `muted`, separated by `/` in `faint`; the last crumb is `fg` 500. Entity ids in the last crumb are mono with a copy button that appears on hover and on focus |
| Centre | Empty |
| Right | Page actions: at most one primary button and two secondary; anything else goes in a `...` menu |

Breadcrumbs per route:

| Route | Breadcrumb |
| --- | --- |
| `/app` | Overview |
| `/app/runs` | Runs |
| `/app/runs/[id]` | Runs / `run_118fbcf4a160`. For an eval run: Evals / `evr_...` / `run_...` |
| `/app/agents` | Agents |
| `/app/agents/[id]/...` | Agents / IT triage |
| `/app/agents/[id]/versions/new` | Agents / IT triage / New version |
| `/app/evals` | Evals |
| `/app/evals/[id]` | Evals / `evr_4fd05d84d2f1` |
| `/app/metrics` | Metrics |

### 4.5 Command palette

`cmdk` through shadcn's `command` component, opened with `Ctrl/Cmd K` or the sidebar search button. 560px wide, top at 20% of the viewport, radius 12, level-3 elevation.

| Group | Items | Source |
| --- | --- | --- |
| Go to | Overview, Runs, Evals, Metrics, each agent | Static plus `GET /agents` |
| Actions | Run an agent, New version of <agent>, Start eval of <latest candidate>, Copy current page link, Toggle sidebar | Static plus current page context |
| Open by id | If the query matches `run_`, `evr_` or `agt_` plus 12 hex characters: "Open run run_..." | Regex on input; navigation only, no lookup |
| Recent runs | Last 8 runs: status dot, ticket preview, relative time | `GET /runs?limit=8`, fetched when the palette first opens |

There is no free-text search across runs because the API has none (8.9 item 1). The palette does not pretend otherwise: an unmatched query shows "No matches. Paste a run, eval or agent id to open it."

### 4.6 Keyboard shortcuts

Single keys are ignored while focus is in an input, textarea, select or contenteditable.

| Keys | Action | Scope |
| --- | --- | --- |
| `Ctrl/Cmd K` | Command palette | Global |
| `Ctrl/Cmd B` | Toggle sidebar | Global |
| `?` | Shortcut sheet | Global |
| `g` then `o` / `r` / `e` / `m` | Go to Overview / Runs / Evals / Metrics | Global |
| `c` | Open the run composer | Global |
| `j` / `k` or `Down` / `Up` | Move row focus | Tables, span tree |
| `Enter` | Open focused row | Tables |
| `Space` | Peek focused row in a side sheet | Runs table, eval cases |
| `Left` / `Right` | Collapse / expand | Span tree |
| `t` | Toggle Tree / Timeline | Run page |
| `/` | Focus the filter or find field | Tables, run page |
| `1` to `4` | Switch span detail tab | Run page |
| `y` | Copy the id of the focused or current entity | Tables, detail pages |
| `s` | Save as case | Run page |
| `Shift F` | Expand the trace to the full viewport | Run page |
| `Ctrl/Cmd Enter` | Submit | Run composer, new version |
| `Esc` | Close the topmost overlay; clear selection | Global |

Shortcuts are shown where they apply: in tooltips, at the right edge of menu items, and in the `?` sheet. Never as standing text in the layout.

### 4.7 Responsive behaviour

| Width | Behaviour |
| --- | --- |
| 1280 and up | Full sidebar; split panes side by side |
| 1024 to 1279 | Sidebar starts collapsed to the 48px rail; split panes side by side |
| 768 to 1023 | Sidebar is an off-canvas sheet opened from the page bar; tables hide their lowest-priority columns (each table spec says which) |
| Below 768 | Same, plus: run page stacks (tree on top, detail opens as a full-height sheet); page-bar secondary actions fold into `...`; tables become two-line rows (primary text on line 1, meta on line 2); controls rise to 40px |

No bottom tab bar. Four destinations fit in the sheet.

---

## 5. Component specs

All built on the existing shadcn files in `components/ui/`. "New" means add through the shadcn CLI and restyle.

### 5.1 Button (`ui/button.tsx`, rewrite variants)

| Variant | Rest | Hover | Active | Use |
| --- | --- | --- | --- | --- |
| `primary` | fill `fg`, text `bg`, no border | fill `#ffffff` | fill `#d5d8dd` | One per view at most |
| `secondary` | fill `surface`, 1px `line-strong`, text `fg` | border `line-hover`, fill `raised` | fill `active` | Default for everything else |
| `ghost` | transparent, text `muted` | fill `raised`, text `fg` | fill `active` | Toolbars, row actions, icon buttons |
| `danger` | as `secondary` with text `fail` | border `rgb(255 102 92 / 0.4)` | fill `fail-soft` | Roll back, delete. Always confirmed |
| `link` | text `accent`, no underline | underline | | Inline navigation in prose only |

| Size | Height | Padding x | Text | Icon | Radius |
| --- | --- | --- | --- | --- | --- |
| `sm` | 28 | 8 | 13 / 500 | 14 | 6 |
| `md` (default) | 32 | 12 | 14 / 500 | 16 | 6 |
| `lg` | 36 | 14 | 14 / 500 | 16 | 6 |
| `icon-sm` / `icon` | 28 / 32 square | | | 14 / 16 | 6 |

States: disabled is 50% opacity and `not-allowed`. Loading swaps the leading icon for a 14px spinner and keeps the label and width unchanged (no "Saving..." text swap, which makes buttons jump). Focus as in 3.7.

Delete: the `rim` variant, `.rim-button*` CSS, `components/ui/rim-button.tsx` if it exists, `active:scale`.

### 5.2 Input, Textarea, Select (`ui/input.tsx`, `textarea.tsx`, `select.tsx`)

- 32px tall (textarea min 80px), fill `surface`, 1px `line-strong`, radius 6, text 14 `fg`, placeholder `dim`, 10px horizontal padding.
- Hover: border `line-hover`. Focus: as in 3.7. Invalid: border `fail`, message below in 12px `fail` with a 14px alert icon.
- Label above: 12 / 500 `muted`, 6px gap. Optional hint below: 12px `dim`.
- Select trigger looks like an input with a 14px chevron in `dim`. Menu is level-2 elevation; items 28px tall, 13px; selected item gets a 14px check on the right, not a fill.
- Prompt and JSON fields use `font-mono text-13`.

### 5.3 Badges, dots, chips (`ui/badge.tsx`, `app/StatusBadge.tsx`)

Three things that are currently one component:

| Component | Anatomy | Use |
| --- | --- | --- |
| **StatusDot + label** | 6px dot, 6px gap, 13px label in `muted`. No border, no fill, sentence case | Run status and eval status in tables and headers |
| **VerdictChip** | 20px tall, radius 4, 6px horizontal padding, Geist Mono 11 / 600, uppercase. `PASS`: text `pass` on `pass-soft`. `FAIL`: text `fail` on `fail-soft` | Gate verdicts only. The only filled, uppercase badge in the app |
| **Tag** | 20px tall, radius 4, 1px `line-strong`, 12px `muted` text, optional 12px icon | Neutral facts: `eval run`, `seeded`, tool names, `live` |

Status vocabulary:

| Status | Dot | Label |
| --- | --- | --- |
| queued | `faint`, hollow ring | Queued |
| running | `accent`, pulsing | Running |
| succeeded | `pass` | Succeeded |
| failed | `fail` | Failed |
| cancelled | `warn` | Cancelled |
| eval error | `fail` | Error |
| live version | `accent`, steady | Live |

"Live" is shown once per screen region: in the versions table and in the agent header, never as an eyebrow as well.

### 5.4 Table (`ui/table.tsx` restyle, new `app/DataTable.tsx` wrapper)

Plain shadcn `Table`; **no TanStack Table**. The largest list is 100 rows and sorting or filtering is over a server-rendered array. Add TanStack only if a table needs column resizing or virtualisation.

| Part | Spec |
| --- | --- |
| Container | No card. The table runs the full content width between two `line` rules. Inside a panel it runs edge to edge under the panel header |
| Toolbar | 48px row above the header: left, the count ("100 runs", 13px `muted`) and filter chips; right, a 240px filter input and view actions. Same row on every list |
| Header | 32px, 12 / 500 `dim`, sentence case, bottom border `line-strong`, sticky at `top: 48px` with `bg` fill. Sortable headers show a 12px arrow on hover and when active |
| Row | 36px, bottom border `line`. Hover: `raised` at 60%. Focused: 3.7. Selected (peek open): `accent-soft` fill and a 2px `accent` bar at the left edge |
| Cell text | 13px. First column `fg`; other columns `muted`; ids mono 12 |
| Alignment | Text left; numbers right with `tabular-nums`; status left; row actions right |
| Truncation | One line with ellipsis, full value in a tooltip after 400ms. Never the native `title` attribute |
| Row link | The whole row navigates (stretched link on the first cell, as today). Row actions sit above it with `relative z-10` |
| Row actions | Hidden until hover or focus, then up to two 28px ghost icon buttons and a `...` menu. A row never shows a full-width text button at rest |
| Footer | 40px: "Showing the latest 100" on the left. "Load more" on the right appears only when cursor pagination exists (8.9 item 1) |
| Empty | Header row stays; the body is one 160px cell with the empty state (5.9) |
| Loading | Header row plus 8 skeleton rows whose column widths match the real columns |

Time columns show relative time ("2m ago", "3h ago", "Dec 1") in 13px `muted`, with the absolute UTC timestamp in a tooltip. Relative times are computed on the client in a small `<RelativeTime>` component so the server-rendered HTML holds the absolute value (no hydration mismatch, and it works with `cacheComponents`).

### 5.5 Panel (replaces `Card` for layout)

- 1px `line-strong`, radius 8, **no fill**, no shadow.
- Optional header: 40px, title 14 / 600, right slot for a count or one ghost action, bottom border `line`.
- Body padding 16px, or 0 when it holds a table or a list.
- Never nest a panel in a panel. Inside a panel, use `line` dividers.
- `ui/card.tsx` stays for dialogs' internal use if needed, but pages stop importing it.

### 5.6 Tabs (`ui/tabs.tsx`)

Two kinds, never mixed on one row:

| Kind | Look | Use |
| --- | --- | --- |
| **Underline tabs** | 36px row with bottom border `line`. Tab: 13 / 500 `muted`, 12px horizontal padding, optional count in `dim`. Active: text `fg`, 2px `fg` underline flush with the border | Page-level navigation. **These are links** that change the URL (agent tabs) |
| **Segmented control** | 28px, 1px `line-strong`, radius 6, `surface` fill. Segment: 12 / 500 `muted`. Active segment: `active` fill, text `fg`. No recessed track, no shadow | View toggles and small option sets: Tree / Timeline, 7d / 30d / 90d, Pretty / Raw |

### 5.7 Dialog and Sheet (`ui/dialog.tsx`, `ui/sheet.tsx`)

| | Dialog | Sheet |
| --- | --- | --- |
| Use | Confirmations and forms of three fields or fewer | Peek at a row (run, case, version), run composer on small screens, shortcut list |
| Size | 440px wide (confirm), 560px (form) | Right side, 560px or 45vw, full height; full width below 768px |
| Anatomy | Title 14 / 600; body 13px `muted`; footer right-aligned: secondary "Cancel", then the action | 48px header (title, id with copy, "Open full page" link, close); scrolling body; optional 56px sticky footer |
| Elevation | Level 3 | Level 3, 1px left border `line-strong` |

A prompt editor never goes in a dialog (6.6).

### 5.8 Tooltip, Popover, Dropdown

- Tooltip: `raised` fill, 1px `line-strong`, radius 6, 12px text, 400ms open delay, 0ms when moving between adjacent tooltips. May include a key hint on the right.
- Popover: level 2, radius 8, 12px padding. Used for "Save as case" and filter menus.
- Dropdown: level 2, radius 8, 4px padding; items 28px, 13px, radius 4; destructive items in `fail` text; shortcuts right-aligned in mono 11 `dim`.

### 5.9 Empty states

No dashed boxes, no icon tiles. Left-aligned inside the table body or panel it belongs to, 24px padding:

```
No evals yet
An eval runs every case on a candidate and on the live version, then gates.
[New version]   Learn how the gate decides ->
```

- Title 14 / 600 `fg`. One sentence 13px `muted`, max 56ch. One `secondary` button and at most one text link.
- The first-run Overview is the only full-page empty state (6.1).

### 5.10 Skeletons

- Each page exports a skeleton that draws the same page bar, the same panel borders and the same table header as the real page. Only text lines and cells are placeholders.
- Placeholder: `raised` fill, radius 4, height equals the text's line box minus 6px. A 1.4s opacity pulse between 0.5 and 1. No shimmer gradient.
- Structure (borders, headers, tabs) is never skeletonised; it renders at once.

### 5.11 Toasts (new: `sonner`)

- Bottom right, 360px, level 2, radius 8, 13px. One line of text plus one optional action ("View", "Undo").
- Left edge: 2px bar in `pass` or `fail` for outcomes, none for neutral.
- 4s duration, 8s when there is an action; errors stay until dismissed.
- Used for results of actions that do not navigate: case saved, eval started, promoted, rolled back, id copied. Form validation errors stay inline.

### 5.12 Code and JSON viewer (new: `app/CodeBlock.tsx`, `app/JsonView.tsx`)

- Container: `surface` fill, 1px `line`, radius 8. A 32px header: label in 12 / 500 `dim` on the left (for example "Input"), and on the right a wrap toggle, a Pretty / Raw segmented control and a copy button.
- Body: Geist Mono 13 / 20, 12px padding, line numbers in `faint` in a 32px gutter (`user-select: none`).
- Pretty mode for JSON: collapsible objects and arrays (a 12px chevron); keys in `muted`, strings in `fg`, numbers and booleans in `accent`, `null` in `dim`. Strings longer than 240 characters fold to three lines with "Show all (1,204 chars)".
- No syntax-highlighting library. Token colours are limited to the four above.
- Height: fills the pane and scrolls inside it on the run page; `max-height: 480px` elsewhere.
- Copy copies the raw text, not the pretty rendering, and confirms by swapping the icon to a check for 1.5s (no toast for this one).

Prompt diff (`app/PromptDiff.tsx`, using the `diff` package's `diffLines`): unified view, two line-number gutters, removed lines on `fail-soft` with a `-` sign, added lines on `pass-soft` with a `+` sign, unchanged runs longer than 6 lines folded to "12 unchanged lines". This is the one place green and red mean added and removed rather than pass and fail; it is a diff convention users expect, and the landing page's `PromptEditor` already does it.

### 5.13 Trace components (new: `app/trace/*`)

Span kinds, without adding hues:

| Kind | Icon (lucide) | Waterfall bar | Row text |
| --- | --- | --- | --- |
| `agent` | `bot` | 1px `line-hover` outline, no fill | `fg` |
| `llm` | `sparkles` | solid `accent` | `fg` |
| `tool` | `wrench` | solid `muted` at 60% | `fg` |
| any, `status: error` | kind icon in `fail` | solid `fail` | `fail` |
| any, `status: running` | kind icon in `accent` | `accent` with a moving 45-degree stripe; right edge grows with elapsed time | `fg` |

Bars are 8px tall, radius 2, minimum width 2px.

### 5.14 Stat tile (new: `app/Stat.tsx`)

- Not boxed. Tiles sit in one row inside a single panel, separated by 1px `line` verticals. 16px padding.
- Label on top: 12 / 500 `dim`. Value: 24 / 600 tabular `fg`. Optional third line, 12px `muted`, for the basis ("over 2 finished runs", "30 days").
- A tile whose basis is thin says so instead of looking authoritative: with fewer than 20 finished runs the success-rate tile shows "2 of 2" as the value and "succeeded" as the label, not "100%".
- Unknown values render the word "unknown" in `muted` at 14px, never a dash and never `$0`.
- No delta arrows and no sparklines until the time-series endpoint exists (8.9 item 2).

### 5.15 Run tape (new: `app/RunTape.tsx`)

The signature element. One cell per recorded run, oldest on the left, newest on the right.

- Cell: 8px wide, 20px tall, 2px gap, radius 2. Succeeded: `pass` at 70%. Failed: `fail`. Running: `accent`, pulsing. Queued or cancelled: `line-hover`.
- Up to 100 cells (the API's `limit` cap). Fewer runs leave the left side empty with `line` placeholders, so the strip has a fixed width and does not imply data that is not there.
- Hover or focus a cell: tooltip with run id, ticket preview (first 80 characters), duration and relative time. Click opens the run. Arrow keys move between cells.
- Caption under the strip: "Last 100 runs" or "All 2 runs" on the left, the time of the oldest and newest on the right.
- Data: `GET /runs?limit=100` (optionally `&agent_id=`). No API change.

### 5.16 Charts

- **Now (no API change):** only the run tape (5.15) and a latency strip (6.8), both plain SVG or divs. No chart library.
- **Later (after 8.9 item 2):** Recharts through shadcn's `chart` component. Line and bar only. One series in `accent`, a comparison series in `muted`; 1px `line` horizontal gridlines only; axis ticks 11px `dim`; a crosshair tooltip styled as a level-2 popover; no area gradients, no rounded bar caps, no legends for a single series. Failed-run counts may use `fail` because that is an outcome.

### 5.17 Small parts

| Component | Spec |
| --- | --- |
| `Kbd` | 18px tall, min-width 18px, radius 4, 1px `line-strong`, `surface` fill, Geist Mono 11 `muted`, 4px horizontal padding. Flat: no bottom lip. Replaces `.key-chip` |
| `CopyButton` / `CopyId` | Mono id followed by a 14px copy icon in `dim` that appears on hover or focus. Click copies; the icon becomes a check for 1.5s. `CopyId` truncates the middle on narrow widths (`run_118f...a160`) |
| `RelativeTime` | See 5.4 |
| `Meter` | 4px tall, radius 2, track `line`, fill `fg` (or `pass` / `fail` when it reports an outcome ratio) |
| `KeyValue` | Two-column list, label 12 / 500 `dim` in a 120px column, value 13px `fg`; 28px rows; no borders |

---

## 6. Page-by-page redesign

Every page: `PageBar` first, then content with a 24px gutter. Wireframes are 1366 wide with the sidebar omitted.

### 6.1 Overview (`/app`)

**Job:** in five seconds, tell me whether what is live is healthy and whether anything is waiting on me. Then let me run something.

```
 Overview                                                              [Run agent  C]
---------------------------------------------------------------------------------------------
 +- Release status ----------------------------------------------------------------------+
 | Agent        Live   Candidate            Runs 30d   Success      p95      Last run     |
 | IT triage    v1     v4  not evaluated          2    2 of 2    214 ms      3m ago    >  |
 | ...          v6     v7  FAIL 0.82 / 0.91     412    97%       1.84 s      1m ago    >  |
 +---------------------------------------------------------------------------------------+

 +- Last 100 runs -----------------------------------------------------------------------+
 | . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . [][] |
 | All 2 runs                                                    16:41 UTC  ->  16:44 UTC |
 +---------------------------------------------------------------------------------------+

 +- 30 days ------------------------------------------------------------------------------+
 | Runs            | Succeeded         | Tokens            | Cost                         |
 | 2               | 2 of 2            | 1,206             | $0                           |
 | real traffic    | finished runs     | input + output    | fake-triage is priced at $0  |
 +---------------------------------------------------------------------------------------+

 Recent runs                                                                   View all ->
 Status        Ticket                                    Agent        Duration  Tokens   When
 * Succeeded   I can't connect to the VPN since this...  IT triage v1   220 ms     603   3m ago
 * Succeeded   I can't connect to the VPN since this...  IT triage v1   100 ms     603   6m ago
```

Content hierarchy:
1. **Release status** table, one row per agent. This replaces the greeting. Columns: agent; live version; latest non-live version with its state (`not evaluated`, `evaluating 7/12`, `PASS` + scores, `FAIL` + scores, `stale`); runs, success and p95 of the **live version** over 30 days; last run. Row opens the agent. Data: `GET /agents`, `GET /metrics?days=30`, and `GET /agents/{id}/evals` per agent (fan-out; fine for a handful of agents, see 8.9 item 3). "Stale" is not derivable from the list today; show `PASS` and let the eval page explain non-promotability (it has `promotable`). `promotable` is in `EvalSummary`, so `PASS, stale` is derivable when `verdict === "pass" && !promotable`.
2. **Run tape** (5.15).
3. **Stat tiles** (5.14). The cost tile's third line explains a $0: if every run in the window used a model priced at zero, say so. If any cost is null: "unknown" with "at least one model has no price".
4. **Recent runs**, 8 rows, same columns as the Runs page minus cost.

**Run composer.** The "Run agent" button in the page bar (and `c`) opens a 480px popover anchored to the button (a bottom sheet below 768px): agent select (hidden when there is one agent), ticket textarea of 5 rows, "Use sample ticket" text button, hint "Runs on the live version", and `Run` with `Ctrl Enter`. On success it navigates to the run page. The composer is not a permanent block on the page.

States:

| State | What shows |
| --- | --- |
| First run (no agents) | Page bar, then one centred block (max 480px, top at 20vh): title "Record your first run" 20 / 600; one sentence; primary button "Load sample agent"; below it, a three-line outline of what will happen (run, trace, save as case). No illustration. Demo sessions also see "Demo sessions can start 5 runs" |
| Agents but no runs | Release status renders; the tape panel shows the empty tape with "No runs recorded yet" and a `secondary` "Run agent" button; recent runs shows the table empty state |
| Loading | Skeleton with the three panel frames and table header drawn; cells pulse |
| API unreachable | One panel, 1px `fail` at 40% border: "Can't reach the Tracebase API", the error string and status in mono, a "Retry" button. The `uv run ...` hint appears only when `NODE_ENV !== "production"` |
| Metrics failed, agents loaded | Release status still renders with dashes in the metric columns and an inline "Metrics unavailable. Retry" in the stat panel |

### 6.2 Runs list (`/app/runs`, new)

**Job:** find a run. Today there is no place that lists more than 8.

```
 Runs                                                                   [Run agent  C]
---------------------------------------------------------------------------------------------
 100 runs   [All] [Succeeded 97] [Failed 3] [Running 0]    Agent: All v     [/ Filter tickets]
---------------------------------------------------------------------------------------------
 Status        Ticket                                Agent       Ver  Duration Tokens   Cost  When
 * Succeeded   I can't connect to the VPN since t... IT triage   v1    220 ms    603     $0   3m ago
 * Failed      Laptop won't boot after the update... IT triage   v1    1.42 s  1,204     $0   9m ago
   max_steps_exceeded
 ...
---------------------------------------------------------------------------------------------
 Showing the latest 100 runs. Eval runs are listed on their eval.
```

- Columns, in priority order: Status, Ticket (flex, one line), Agent, Version, Duration, Tokens, Cost, When. Run id is not a column; it is in the row's peek, its tooltip and `y` copies it. Below 1024px hide Cost, then Tokens, then Version.
- A failed run shows its `error_code` in mono 12 `fail` on a second line under the ticket (row grows to 52px). Failures should be legible without opening them.
- Status chips are counts over the loaded rows and filter client-side. The agent filter is a server parameter (`?agent=agt_...`, mapped to `agent_id`). The filter field does a client-side substring match on the ticket over the loaded rows and says so in its placeholder: "Filter these 100".
- `Space` on a row opens a peek sheet: header (id with copy, status, "Open full page"), the result fields, and a compact span tree. `Enter` opens the page.
- All filter state is in the URL (`?status=failed&agent=...&q=...`).

States: empty (table empty state: "No runs yet", `secondary` "Run agent"); no matches ("No runs match. Clear filters"); loading (table skeleton); error (inline panel with retry).

Needs API for scale: cursor pagination, server-side status and time filters, ticket search (8.9 item 1). Until then the footer line is the honest boundary.

### 6.3 Run detail and trace (`/app/runs/[id]`), the hero screen

**Job:** see what the agent did, step by step, and decide whether to keep it as a test.

What the references do, and what is taken:

| Product | Layout | Taken |
| --- | --- | --- |
| Braintrust | Outline on the left with Tree and Timeline tabs; main pane on the right with Details / Raw tabs; type icons; inline duration, tokens, cost; find scoped to span or trace; fullscreen with `Shift+F` | The whole frame, the inline metrics, find, fullscreen |
| Langfuse | Tree and timeline toggle with the same metrics in both; show/hide metrics; timeline fits the whole trace; peek from tables | Metric parity between views, fit-to-width timeline, peek |
| Vercel Logs | Tree groups by parent; waterfall puts every span on one axis | The naming and the single shared axis |
| LangSmith | Waterfall colour-coded by run type | Not taken: colour per type. One accent plus neutrals (5.13) |

The page is a fixed-height workspace: it fills the viewport under the page bar and the panes scroll internally. The page itself does not scroll on desktop.

```
 Runs / run_118fbcf4a160 [copy]                         [Re-run]  [Save as case  S]  [...]
---------------------------------------------------------------------------------------------
 * Succeeded   IT triage  v1  fake-triage   3m ago      220 ms   4 steps   603 tok   $0
---------------------------------------------------------------------------------------------
 [Tree|Timeline]  [/ Find in trace]   [<>] | agent.run                        * ok   182 ms
--------------------------------------------| -------------------------------------------------
 v [bot] agent.run        [=========] 182ms | [Summary] [Input] [Output] [Attributes] [Raw]
   [spk] llm.generate     [=        ]  18ms | -------------------------------------------------
   [wr ] tool.search_run  [   ==    ]  47ms |  Ticket
   [spk] llm.generate     [       = ]  23ms |  I can't connect to the VPN since this morning.
                                            |  It says authentication failed. I'm working from
                                            |  home and can't reach the file server.
                                            |
                                            |  Result
                                            |  action       resolve
                                            |  category     network
                                            |  priority     P2
                                            |  runbook_id   rb_vpn_auth
                                            |  summary      Matches runbook rb_vpn_auth: VPN:
                                            |               authentication failed.
                                            |
                                            |  Timing
                                            |  queued 12 ms   ran 220 ms   in spans 182 ms
--------------------------------------------+-------------------------------------------------
   left pane 40% (min 320px), draggable divider, right pane fills
```

**Run header strip** (40px, under the page bar): status dot and label; agent (link), version, model in mono; started (relative); then right-aligned measurements: duration, steps, tokens (tooltip: input and output split), cost. One line, 13px. This replaces the two-tone header and the stat strip.

**Left pane: the outline**

| Part | Spec |
| --- | --- |
| Toolbar (40px) | Segmented Tree / Timeline; find field (`/`); expand-all / collapse-all icon button |
| Tree rows (28px) | Indent 16px per level with 1px `line` guides; 12px chevron for parents; 14px kind icon; name in mono 12; a 96px mini-bar column showing the span's offset and width against the whole run; duration right-aligned, 12px tabular `muted`. Tokens appear as a second right column when the pane is wider than 440px |
| Timeline mode | The name column narrows to 180px and the bar column takes the rest. A sticky 24px axis on top with 4 to 6 ticks at round values (0, 50 ms, 100 ms, ...) and faint vertical gridlines in `line`. The whole run always fits the width; no horizontal scroll. Hovering a bar shows start offset, duration and end |
| Selected row | `accent-soft` fill, 2px `accent` left bar. Selection is in the URL: `?span=<id>` |
| Error rows | Icon and name in `fail`; ancestors of an errored span get a 4px `fail` dot after their name so a collapsed tree still shows where it failed |
| Find | Substring match on span name and on stringified input and output. Matching rows stay, others dim to 40%; `Enter` and `Shift+Enter` step through matches; a count ("2 of 5") sits in the field |

Default selection is the root span. With nothing else selected the right pane shows the run summary, so the page opens on the answer, not on a blank pane.

**Right pane: span detail**

- Header (40px): kind icon, span name in mono 13 / 500, status dot, then duration, tokens (in and out) and cost when the span has them.
- Tabs (underline, 36px):

| Tab | Root span (`agent.run`) | `llm` span | `tool` span |
| --- | --- | --- | --- |
| Summary | Ticket; Result as a `KeyValue` list (or the error block); Timing line | Step number, message count, tokens in and out, cost, duration (from `input` and the span fields) | Tool name, arguments as `KeyValue`, approval (`attrs.approval`), duration |
| Input | `JsonView` of `span.input` | same | same |
| Output | `JsonView` of `span.output` | same | same |
| Attributes | `KeyValue` of `span.attrs`; hidden when empty | same | same |
| Raw | The whole span as JSON | same | same |

- A failed run's Summary leads with an error block: `error_code` in mono `fail`, `error_message` in 13px `fg`, on a `fail-soft` panel.
- **Not possible today:** a rendered conversation ("Thread") view for LLM spans. The runtime records `{"step": n, "messages": <count>}` as an LLM span's input (`api/app/runtime/agent.py`), not the messages themselves. Until that changes (8.9 item 5) the LLM Summary tab says "This span recorded 4 messages; message contents aren't captured yet" and nothing is mocked.

**Timing line.** The run reports 220 ms, the root span 182 ms. Show the breakdown as three labelled numbers. `queued` is `started_at - created_at` and `ran` is `duration_ms`; both fields are already returned by the API (`RUN_SELECT` selects `started_at` and `finished_at`) but are missing from the `RunSummary` type in `lib/runs.ts`. Add them to the type. No API change.

**Actions**

| Action | Behaviour |
| --- | --- |
| Save as case (`s`) | Popover anchored to the button: the ticket (read-only, 3 lines), "Correct category" select prefilled with the agent's answer, hint "Change it if the agent was wrong", `Save`. Hidden for eval runs and while the run is active. After saving, the button becomes a disabled "Saved as case" tag linking to the agent's Cases tab. (The API allows one case per run.) |
| Re-run | Starts a new run of the same agent with the same ticket on the **current live** version, then navigates to it. Tooltip states that. Uses the existing `POST /agents/{id}/runs` |
| `...` menu | Copy run id, Copy link to this span, Open agent, Open eval (eval runs only) |

**Live run**
- Status shows "Running" with the pulsing dot; the header's duration ticks on the client from `started_at`.
- Spans appear as they are recorded. The newest running span is auto-selected ("follow" mode) until the user selects a span by hand; a small "Follow" toggle in the outline toolbar turns it back on.
- Running bars grow with elapsed time and carry the stripe (5.13).
- Transport: the existing `RefreshWhileActive` 1s `router.refresh()` until SSE lands (8.9 item 4). Because selection lives in the URL and pane sizes in `localStorage`, a refresh does not reset the view.
- When the run finishes: a toast "Run succeeded in 220 ms" only if the tab was hidden while it finished (Page Visibility API); otherwise the header changing is enough.

States:

| State | What shows |
| --- | --- |
| Loading | Page bar with the id from the URL; header strip skeleton; two pane frames; 6 skeleton rows in the outline |
| Queued, no spans yet | Outline: "Waiting for the first step". Right pane: Summary with the ticket and "Result will appear here" |
| Not found | "Run not found" with the id in mono, "It may belong to another workspace or have been cleared by the nightly demo reset", link to Runs |
| Load error | Inline panel with the error and Retry |
| Below 768px | Header strip wraps to two lines; outline is the page; tapping a span opens the detail as a full-height sheet |

Implementation notes: `react-resizable-panels` (shadcn `resizable`) for the divider, sizes persisted with its `autoSaveId`. No virtualisation: spans are bounded by `max_steps` (20 or fewer steps, so tens of rows). The outline and detail are client components fed by one server-fetched `RunDetail`.

### 6.4 Agents list (`/app/agents`, new, small)

A table: Agent, Live version, Model, Tools, Cases, Runs, Last run. Row opens the agent. It exists so the breadcrumb "Agents" goes somewhere and so the workspace scales past what the sidebar can list. Data: `GET /agents` (`case_count` is only on the detail response, so the Cases column needs one detail call per agent or is dropped; drop it).

### 6.5 Agent detail (`/app/agents/[id]/...`)

**Job:** the release console for one agent. What is live, what is waiting, and the cases that guard it.

Structure: a shared `layout.tsx` renders the page bar, the agent header and URL tabs; each tab is its own route segment.

```
 Agents / IT triage                                         [Run agent]  [New version  N]
---------------------------------------------------------------------------------------------
 IT triage   * Live v1     fake-triage    search_runbooks    6 steps    agt_f8477b00a978 [copy]
---------------------------------------------------------------------------------------------
  Overview    Versions 4    Evals 2    Cases 1    History 2
---------------------------------------------------------------------------------------------
```

**Tab: Overview** (`/app/agents/[id]`)

```
 +- Release ------------------------------------------------------------------------------+
 |  LIVE  v1  3d53cd9c          <--        CANDIDATE  v4  41767cba                        |
 |  serving since 16:47 UTC                not evaluated            [Eval against live]   |
 +---------------------------------------------------------------------------------------+

 +- Live prompt (v1) -------------------------- [copy] -+  +- Last 100 runs --------------+
 |  1  You are an IT helpdesk triage agent.            |  | . . . . . . . . . . . . [][] |
 |  2  Classify the ticket into exactly one of:        |  | All 2 runs                   |
 |  3  access, network, hardware, software, ...        |  +------------------------------+
 |  ...                                                |  +- Live version, 30 days ------+
 |                                                     |  | Runs        2                |
 |                                                     |  | Succeeded   2 of 2           |
 |                                                     |  | p50 / p95   160 / 214 ms     |
 |                                                     |  | Cost        $0               |
 +-----------------------------------------------------+  +------------------------------+
```

- **Release panel.** Left: the live version. Right: the newest version that is not live, with its state and exactly one next action:

| Candidate state | Shown | Action |
| --- | --- | --- |
| No candidate | "No candidate. Save a new version to change this agent." | `secondary` "New version" |
| Not evaluated | "not evaluated" | `primary` "Eval against live" |
| Eval running | "Evaluating, 7 of 12 cases" with a `Meter` | "View eval" |
| Passed, promotable | `PASS` chip, scores, "0 regressions" | `primary` "Promote v4" (confirm dialog) |
| Passed, not promotable | `PASS` chip + `warn` text "Live changed since this eval" | `primary` "Re-run eval" |
| Failed | `FAIL` chip, scores, "2 regressions" | `secondary` "View eval" |
| Eval errored | "Eval crashed" in `fail` | "View eval", "Retry" |

- **Live prompt**: read-only `CodeBlock` of the live version's `system_prompt`, 60% width, with model, tools and max steps in the header strip above.
- Right rail: the agent's run tape and the live version's 30-day numbers (from `GET /metrics`, filtered to this agent's live version).

**Tab: Versions** (`/versions`)

| Column | Content |
| --- | --- |
| Version | `v4` in mono 13 / 500; a `Live` dot-label on the live one |
| Gate | Derived by joining the agent's evals on `candidate_version_id`, newest first: `PASS 1.00 / 1.00`, `FAIL 0.00 / 1.00`, "Evaluating", "Not evaluated", or "Live" |
| Model | mono 12 |
| Tools | `Tag`s |
| Steps | number |
| Hash | first 8 characters, mono 12 `dim`, copy on hover |
| Created | relative time |
| Row actions (on hover) | "Eval against live" (flask icon button with tooltip), "Diff against live", `...` menu with "Use as base for a new version" and, on the live row when `canRollBack`, "Roll back" in `fail` text |

Row click opens a peek sheet: the version's prompt, and a "Diff against live" toggle that switches the body to `PromptDiff`. Newest first.

**Tab: Evals** (`/evals`)

Columns: Verdict (`VerdictChip`, or status dot-label while running or errored); Comparison (`v3 -> v1`, with "live at the time" in the tooltip); Score (candidate, baseline and the delta, the delta in `pass` or `fail` only when non-zero); Cases; Started (relative); Took (`finished_at - created_at`); id (mono, copy on hover). Row opens the eval.

**Tab: Cases** (`/cases`)

Columns: Ticket (two-line clamp, row height 52px), Expected (`Tag`), Source (run id link, or `seeded` tag), Added (relative). Row click opens a sheet with the full ticket, expected category and the source run link. Toolbar: count, a filter field, and a category filter.

- Adding a case by hand and editing or deleting a case are **not possible today**: `POST /agents/{id}/cases` requires a `run_id` and there are no update or delete routes (8.9 item 8). The toolbar therefore has no "Add case" button; the empty state says "Open any run and choose Save as case".

**Tab: History** (`/history`)

A table, not a dotted timeline: When (absolute UTC, since this is an audit log), Change ("Promoted" or "Rolled back"), From, To, Eval (link, when present). Newest first.

States for the agent pages: per-tab table skeletons under the already-rendered header and tabs; per-tab empty states (5.9); not found and error as on the run page.

### 6.6 New version (`/app/agents/[id]/versions/new`, replaces the dialog)

**Job:** change the prompt, see exactly what changed against live, and send it to the gate in one step.

```
 Agents / IT triage / New version                            [Cancel]  [Save and eval  Ctrl+Enter]
---------------------------------------------------------------------------------------------
 Base: v1 (live) v      Model [fake-triage    v]   Max steps [ 6 ]   Tools [x] search_runbooks
---------------------------------------------------------------------------------------------
 System prompt                                  | Changes against v1 (live)          +2  -1
------------------------------------------------|--------------------------------------------
  1  You are an IT helpdesk triage agent.       |  1  1   You are an IT helpdesk triage agent.
  2  Classify the ticket into exactly one of:   |  2  2   Classify the ticket into exactly one of:
  3  access, network, hardware, software,       |  3    - access, network, hardware, software,
  4  security, other.                           |     3 + access, network, hardware, software.
  5  ...                                        |     4 + Never answer "other".
                                                |      ... 9 unchanged lines
------------------------------------------------+--------------------------------------------
 Saving creates v5. It is immutable and serves no traffic until it passes the gate and you promote it.
```

- Full page, two panes, 50 / 50, resizable. Left: a mono textarea with a line-number gutter (a `<textarea>` over a synced gutter; no CodeMirror or Monaco, which would be a large dependency for one field). Right: `PromptDiff` recomputed as the user types (debounced 150ms).
- Config row above the panes. Model is a select of the model ids present in this agent's existing versions plus "Other", which reveals the current free-text input with its pattern validation. Base defaults to the live version; `?base=<version_id>` preselects another (used by "Use as base" on the Versions tab).
- Config changes show in the diff header as tags: `model: fake-triage -> gemini-...`, `max steps: 6 -> 8`, `tools: +search_runbooks`.
- Buttons: `primary` **Save and eval** (creates the version, starts an eval against live, navigates to the eval page) and, in the `...` next to it, "Save only". Both are disabled with a tooltip "No changes against v1" when prompt, model, tools and steps are all identical; the API refuses identical content anyway, so this turns a server error into a disabled button.
- `Save and eval` is two existing server actions in sequence (`createVersion`, then `startEval`). If the eval fails to start, the version still exists: navigate to the Versions tab with an error toast "v5 saved. The eval didn't start: <error>. Retry".
- Leaving with unsaved edits triggers a confirm dialog ("Discard changes?").
- Below 1024px the panes become two tabs: Edit and Changes.

### 6.7 Eval detail (`/app/evals/[id]`)

**Job:** the verdict, why, and which cases moved.

```
 Evals / evr_4fd05d84d2f1 [copy]                               [Re-run eval]  [Promote v2]
---------------------------------------------------------------------------------------------
 |  FAIL   v2 is blocked                                   v2 candidate      v1 live
 |         IT triage, 1 case, finished 16:45 UTC             0.00              1.00
 |                                                           -1.00
 |  1. Candidate mean 0.00 is below the live version's 1.00
 |  2. Regressed: "I can't connect to the VPN since this morning. It says authentication failed..."
---------------------------------------------------------------------------------------------
 > What changed in v2            prompt +1 -1, model unchanged, tools unchanged       [Show diff]
---------------------------------------------------------------------------------------------
 1 case   [All 1] [Regressed 1] [Improved 0] [Unchanged 0]                  [/ Filter cases]
---------------------------------------------------------------------------------------------
 Case                                              Expected    v2 candidate    v1 live    Change
 I can't connect to the VPN since this morning...  network     x other         v network  Regressed
```

**Verdict block**
- A full-width block with a 3px left rule in `pass` or `fail` (the "|" in the wireframe). `VerdictChip`, then the sentence at 24 / 600: "v2 passed the gate" or "v2 is blocked". Meta line in 13px `muted`.
- Right side: the two mean scores at 24 / 600 tabular with their version labels, and the delta under the candidate in `pass` or `fail` (neutral `muted` when zero).
- Reasons as a plain numbered list, 13px `fg`, full text, wrapping. Case names inside reasons are quoted and link to that row.
- The gate rule is one line of 12px `dim` under the reasons: "Gate: mean category match on the candidate must be at least the live version's. One trial per case." No "Day 3".

**Actions**

| Condition | Page-bar actions |
| --- | --- |
| `promotable` | `primary` "Promote v2" (confirm dialog: "v2 will serve all new runs. v1 stays available for rollback.") |
| `verdict === "pass" && !promotable` | A `warn` line in the verdict block: "Live changed after this eval ran, so it can't promote." and `primary` "Re-run eval" |
| `verdict === "fail"` | `secondary` "Re-run eval", `secondary` "New version from v2" (goes to 6.6 with `?base=`) |
| Running | No actions; a progress line replaces the scores: "Running 7 of 12 cases" with a `Meter`. Progress is the count of results whose scores are non-null |
| Error | Verdict block in `fail`: "The eval crashed", `error_message` in mono, `secondary` "Re-run eval" |

**What changed** (collapsed by default, one 40px row): a summary computed from the two versions (`GET /agents/{id}` returns every version's prompt, model, tools and steps), expanding to `PromptDiff`. This is what answers "why did it regress?".

**Cases grid**
- Columns: Case (flex, one line, tooltip with full text), Expected (`Tag`), candidate result, baseline result, Change.
- Result cell: a 14px check in `pass` or cross in `fail`, then the category the run answered in mono 12 (or the run status if it produced no answer). No bordered pill.
- Change: "Regressed" in `fail`, "Improved" in `pass`, "Same" in `dim`. Regressed rows also get a `fail-soft` row fill.
- Sorted regressed first, then improved, then the rest. Filter chips with counts; state in the URL.
- Clicking a result cell opens that run in a peek sheet (compact trace) with "Open full page". Clicking the row opens a compare sheet: candidate output and baseline output side by side as two `KeyValue` columns with differing fields highlighted, each with a link to its run. Data: two `GET /runs/{id}` calls made when the sheet opens.
- While running, pending cells are 16px skeleton bars; rows fill in as results arrive (same 1s refresh as today).

States: loading skeleton draws the verdict block frame and table header; not found and error as elsewhere.

### 6.8 Metrics (`/app/metrics`)

**Job:** compare versions on real traffic. Be honest that there is no time dimension yet.

```
 Metrics                                                            [7d | 30d | 90d]
---------------------------------------------------------------------------------------------
 +- 30 days, real traffic (eval runs excluded) -------------------------------------------+
 | Runs            | Succeeded         | Versions with traffic | Cost                     |
 | 2               | 2 of 2            | 1                     | $0                       |
 +---------------------------------------------------------------------------------------+

 +- Latency, last 100 runs ---------------------------------------------------------------+
 | 400ms |                                                                                |
 | 200ms |                                        o                                       |
 |   0   |                             o                                                  |
 |        16:41                                                                 16:44 UTC |
 +---------------------------------------------------------------------------------------+

 By version
 Agent       Version           Runs   Success            p50      p95    Avg tokens    Cost
 IT triage   v1 * Live            2   2 of 2 [=====]   160 ms   214 ms        603       $0
             v3                  14   93%    [====-]   171 ms   240 ms        611       $0
```

Without API changes:
1. **Stat tiles** over the window (as on Overview, with "Versions with traffic").
2. **Latency strip**: a dot plot of the last 100 runs, x = start time, y = duration, one dot per run (5px; `fail` for failed runs, `accent` for live-version runs, `muted` for others). It is drawn from `GET /runs?limit=100`, is captioned "last 100 runs", and is independent of the 7 / 30 / 90 day control, which the caption states. Plain SVG.
3. **By version** table, grouped by agent (the agent name shows once per group). Success shows the rate plus a 48px `Meter`; with fewer than 20 finished runs it shows "n of m" instead of a percentage. Sortable by any numeric column. The live row carries the `Live` dot-label.

With API changes (8.9 item 2), added above the table as a 2x2 grid of panels, each 220px tall: Runs per day (stacked bars: succeeded neutral `muted`, failed `fail`), Success rate per day (line), p50 and p95 latency per day (two lines: `accent` and `muted`), Cost per day (bars; a day with any unknown cost is hatched and labelled "unknown" in the tooltip, never drawn as zero). Promotions and rollbacks are drawn as vertical marker lines labelled `v1 -> v3`, from `GET /agents/{id}/promotions`; that is the chart a release tool should have, and it needs only the time series.

States: empty window ("No runs in the last 7 days. Try 30 days" with the control right there); loading skeleton with panel frames; error panel with retry.

### 6.9 Things that look like features but are not built

Do not draw UI for these until the backend exists; where a control is implied by the layout, this is what it does today.

| Implied control | Today |
| --- | --- |
| `+` next to "Agents" in the sidebar | `POST /agents` exists but there is no create-agent UI and no spec for one in this plan. For now `+` opens a menu with one item, "Load sample agent" (disabled with a tooltip if it is already loaded). Building a create-agent form is out of scope |
| Workspace switcher | One workspace. The dropdown shows the workspace and sign-out only |
| Settings, API keys, members | Not in the product. No nav items |
| Approvals (F5) | Low-risk calls run automatically. High-risk calls appear in the Overview queue. Review the target and decide on the run page. |

### 6.10 Auth and kit pages (listed, lower priority)

These live in `D:\chat\kit\web` and are synced into both Tracebase and Conduit by `kit/sync.mjs`. Edit them in the kit, then sync; a direct edit in `tracebase/web` is overwritten on the next sync.

| Page | File (kit) | Pass needed |
| --- | --- | --- |
| `/login` | `app/login/page.tsx`, `components/auth/SocialButtons.tsx`, `fields.tsx` | Align controls with 5.1 and 5.2 using only kit-contract tokens: 36px inputs and buttons, 6px radius, neutral primary button, 12px labels. The demo link becomes a full-width `secondary` button, "Try the demo", not an underlined sentence |
| `/signup` | `components/auth/SignUpForm.tsx` | Same; inline field errors per 5.2 |
| `/forgot-password`, `/reset-password` | `components/auth/PasswordResetForms.tsx` | Same |
| `/onboarding` | `components/auth/NameWorkspaceForm.tsx` | Same; one field, one button |
| `/auth/error`, `/auth/verified` | `app/auth/*` | Same shell; one title, one sentence, one action |
| `not-found`, `error` | `app/not-found.tsx`, `app/error.tsx` | Left-aligned title, one sentence, one link. Inside `/app`, add product-owned `app/app/not-found.tsx` and `app/app/error.tsx` so these render inside the shell |
| Shell | `components/auth/AuthShell.tsx` | Keep: logo top-left, 360px column. Remove any card border around the form if present |

Because the kit contract only allows `bg, surface, line, muted, fg, accent, on-accent, danger`, `rounded-sm/md` and `text-xs..3xl`, the auth pages cannot use `.app` tokens unless the contract is widened in both products. Recommendation: keep them on global tokens and Host Grotesk; they are brand pages, closer to the landing page than to the tool. The only cross-product decision is the neutral primary button (section 10).

---

## 7. Interaction details

### 7.1 Live updates

| Surface | Now | After SSE |
| --- | --- | --- |
| Run page | `RefreshWhileActive` 1s `router.refresh()` while `queued` or `running`; durations tick on the client between refreshes | Subscribe to span events; append spans without a refresh |
| Eval page | Same component while the eval is active | Per-case result events |
| Runs list and Overview | Refresh every 5s only while at least one visible row is active; stop when none are | Unchanged |
| Tab hidden | Pause all polling (Page Visibility); refresh once on return | Same |

Never animate a number counting up. Elapsed time is the only value that changes continuously.

### 7.2 Optimistic actions and pending states

| Action | Behaviour |
| --- | --- |
| Start run | Button shows a spinner; on success navigate to the run page, which opens in the queued state. No optimistic row |
| Save as case | Popover closes at once; the button becomes "Saved as case" optimistically (`useOptimistic`); on error it reverts and an error toast explains |
| Start eval | Button spinner, then navigate to the eval page (running state). From the Versions table: the row's Gate cell becomes "Evaluating" optimistically and a toast offers "View" |
| Promote, Roll back | Not optimistic. These move the live pointer; wait for the server, then toast and revalidate |
| Create version | Button spinner; navigate on success |

All mutations keep using server actions with `useActionState`. Add `revalidatePath` calls for the new routes (`/app/runs`, the agent tab segments).

### 7.3 Confirmations

| Action | Confirmation |
| --- | --- |
| Promote | Dialog. Title "Promote v4 to live?". Body: "v4 will serve all new runs of IT triage. v1 stays available; you can roll back." Buttons: Cancel, `primary` Promote |
| Roll back | Dialog. Title "Roll back to v1?". Body: "v1 will serve all new runs. This undoes the last promotion (v1 -> v3)." Buttons: Cancel, `danger` Roll back |
| Discard version edits | Dialog, only if the form is dirty |
| Everything else | No confirmation. Runs, evals and cases are cheap and visible |

No "type the name to confirm". Nothing here deletes data.

### 7.4 Toast copy

| Event | Toast |
| --- | --- |
| Case saved | "Saved as a case. Every eval of IT triage now checks it." Action: View |
| Eval started | "Eval of v4 against v1 started." Action: View |
| Promoted | "v4 is live." Action: Undo (calls rollback, with its confirm dialog) |
| Rolled back | "Rolled back to v1." |
| Copied | No toast; the icon confirms |
| Action failed | The API's error string, prefixed with what was attempted: "Couldn't start the eval: <error>" |
| Demo limit reached | "Demo sessions can start 5 runs. Sign up to keep going." Action: Sign up |

### 7.5 Keyboard navigation in tables and the tree

- One tab stop per table (roving `tabindex`). `j` / `k` or arrows move; `Home` / `End` jump; `Enter` opens; `Space` peeks; `y` copies the id.
- Focus is restored to the originating row when a sheet closes or on browser back.
- The span tree implements the WAI-ARIA tree pattern (`role="tree"`, `treeitem`, `aria-expanded`, `aria-selected`, `aria-level`). Tables keep native `<table>` semantics; the stretched link is the accessible name of the row.

### 7.6 Copy to clipboard

- Every id shown in a page bar, header strip, sheet header or table cell is a `CopyId`.
- `y` copies the current page's entity id on detail pages.
- "Copy link to this span" in the run page's `...` menu copies the URL including `?span=`.
- JSON and code blocks have a copy button in their header (5.12).

### 7.7 URL state

Everything a user would want to share or come back to is in the URL: tab (path segment), filters and sort (`?status=`, `?agent=`, `?q=`, `?sort=`), selected span (`?span=`), metrics window (`?days=`), eval case filter (`?show=regressed`). Pane sizes and the Tree / Timeline choice are per-user preferences and go in `localStorage`.

### 7.8 Number and time formatting (`lib/format.ts`, extend)

| Value | Rule | Examples |
| --- | --- | --- |
| Duration | Under 1s: integer ms. 1 to 60s: two decimals. Over 60s: `1m 04s` | `220 ms`, `1.42 s`, `1m 04s` |
| Cost | Exactly zero: `$0`. Under $0.01: four significant decimals. Otherwise two decimals. Null: `unknown` | `$0`, `$0.0042`, `$1.27`, `unknown` |
| Tokens and counts | Thousands separators; 10,000 and up may abbreviate in tiles only (`12.4k`) with the exact value in a tooltip | `603`, `1,206` |
| Rates | Fewer than 20 samples: `n of m`. Otherwise an integer percentage; one decimal at 99 and above | `2 of 2`, `93%`, `99.4%` |
| Scores | Two decimals | `0.82` |
| Relative time | `now`, `42s ago`, `3m ago`, `5h ago`, then `Dec 1`; absolute UTC in the tooltip | |
| Plurals | A real pluraliser | `1 case`, `2 cases` |

Keep `format.ts` deterministic and locale-free for server rendering; relative time runs on the client only.

---

## 8. Implementation plan

Phases are ordered so each one leaves the app working and visibly better. Verify each in the browser at 1366x600 and at 390 wide before moving on. Run `pnpm lint`, `pnpm test` and `pnpm build` at the end of every phase (`cacheComponents` errors only show up in the build).

### 8.1 New dependencies

| Package | Added by | Why | Why not something else |
| --- | --- | --- | --- |
| Geist Sans | `next/font/google` (`Geist`) | App UI font (2.5) | No new npm package; Geist Mono already comes from the same loader |
| `cmdk` | `shadcn add command` | Command palette (4.5) | The standard; small; Radix-compatible |
| `sonner` | `shadcn add sonner` | Toasts (5.11) | shadcn's default toast; handles stacking and swipe |
| `react-resizable-panels` | `shadcn add resizable` | Split panes on the run page and the version editor | Hand-rolled drag handles get keyboard and touch support wrong |
| `diff` | direct | Line diff for prompts (5.12) | Small and dependency-free; a diff viewer component library would bring its own styles |
| `recharts` | `shadcn add chart`, **phase 8 only** | Time-series charts | Not before the API can feed it |

Also add through shadcn (no new npm packages beyond `radix-ui`, already installed): `popover`, `breadcrumb`, `scroll-area`.

Not adding: TanStack Table (5.4), a virtualiser, CodeMirror or Monaco (6.6), a syntax highlighter (5.12), a date library, `nuqs`, a state manager.

### 8.2 Phase 1: foundations (tokens, type, primitives)

- [ ] `app/layout.tsx`: load `Geist` as `--font-geist-sans` next to the two existing fonts.
- [ ] `app/globals.css`: add `--text-13`; add the `.app` scope with the colour, radius, font, `--text-xl`, easing and duration tokens from section 3; add the shadcn mapping inside `.app`; add `.app svg.lucide { stroke-width: 1.5 }`; delete `.rim-button*` and `.key-chip`; delete `--ease-press`.
- [ ] `lib/utils.ts`: register `text-13` with `tailwind-merge`.
- [ ] `components/ui/button.tsx`: rewrite variants and sizes per 5.1; remove `rim` and `active:scale`.
- [ ] `components/ui/input.tsx`, `textarea.tsx`, `select.tsx`, `checkbox.tsx`, `label.tsx`: restyle per 5.2.
- [ ] `components/ui/badge.tsx`: reduce to the `Tag` look; `components/ui/VerdictChip.tsx`: keep for the landing page, add an app variant or a separate `app/VerdictChip.tsx` per 5.3.
- [ ] `components/ui/table.tsx`, `tabs.tsx`, `dialog.tsx`, `sheet.tsx`, `tooltip.tsx`, `dropdown-menu.tsx`, `skeleton.tsx`, `separator.tsx`: restyle per section 5; add `app` to every portal content element.
- [ ] Add `components/ui/popover.tsx`, `command.tsx`, `sonner.tsx`, `resizable.tsx`, `breadcrumb.tsx`, `scroll-area.tsx`, `kbd.tsx`.
- [ ] `lib/format.ts`: extend per 7.8; add tests in `lib/format.test.ts`.
- [ ] `lib/runs.ts`: add `started_at` and `finished_at` to `RunSummary`, and `started_at` / `ended_at` to `Span` (the API already returns them).
- [ ] Temporarily keep `PageParts.tsx` working so pages still render; swap `variant="rim"` call sites to `variant="primary"`.

Acceptance:
- [ ] `/` (landing) is pixel-identical before and after. Compare screenshots at 1366 and 390.
- [ ] `/login` and `/onboarding` are unchanged.
- [ ] Every `/app` page renders in Geist Sans; ids are still mono.
- [ ] No gradient, glow or scale-on-press remains under `/app`. Search the built CSS for `rim-button` and `key-chip`: zero matches.
- [ ] Dialog, select menu, dropdown and tooltip pick up the app tokens (they are portalled, so check each one by eye).
- [ ] Tab through the Overview: every control shows the new focus ring.

### 8.3 Phase 2: shell

- [ ] `components/app/AppShell.tsx`: rewrite per 4.2 and 4.3. Root element gets `className="app"`. Remove the inset variant, the top bar and the "Press Ctrl B" hint. Keep `Suspense` around everything that reads the session or the API.
- [ ] `components/app/SidebarNav.tsx`: restyle `NavLink`; add Runs and Evals; add the workspace dropdown and search button; rework `UserMenu`.
- [ ] New `components/app/PageBar.tsx` (server component: breadcrumb and actions slots) and `components/app/CopyId.tsx`, `RelativeTime.tsx` (client).
- [ ] New `components/app/CommandMenu.tsx` (client; lazy-loads recent runs on first open through a server action or a route handler under `app/app/`).
- [ ] New `components/app/Shortcuts.tsx` (client): one `keydown` listener for the global keys in 4.6, the `g` chord, and the `?` sheet. Mount it in `AppShell` inside `Suspense`.
- [ ] Mount `<Toaster />` in `AppShell`.
- [ ] New `app/app/not-found.tsx` and `app/app/error.tsx` so both render inside the shell.
- [ ] Add `PageBar` to each existing page as its first child (pages are otherwise untouched in this phase).

Acceptance:
- [ ] Sidebar is flush, 232px, on the same canvas as the content, with one hairline between them.
- [ ] `Ctrl K` opens the palette; typing `run_` plus a real id and pressing Enter opens that run; arrow keys and Esc work; focus returns to where it was.
- [ ] `g r` goes to Runs (404 until phase 4 is fine if phase order is kept; otherwise wire it then). `?` opens the shortcut sheet. Single keys do nothing while typing in the ticket textarea.
- [ ] `Ctrl B` collapses to the icon rail and the state survives a reload.
- [ ] At 390 wide the sidebar is an off-canvas sheet and the page bar shows the toggle.
- [ ] `pnpm build` passes with `cacheComponents` (no "uncached data outside Suspense" errors).
- [ ] Active nav item is correct on `/app`, `/app/metrics`, an agent page and a run page.

### 8.4 Phase 3: shared display components

- [ ] New `components/app/Panel.tsx`, `Stat.tsx`, `KeyValue.tsx`, `Meter.tsx`, `EmptyState.tsx` (new anatomy), `ErrorPanel.tsx`.
- [ ] New `components/app/DataTable.tsx` (toolbar, header, footer and empty slots around `ui/table`) and `components/app/useRowKeys.ts` (roving focus, `j`/`k`, Enter, Space, `y`).
- [ ] `components/app/StatusBadge.tsx`: replace with `StatusDot`, `RunStatus`, `EvalStatus`, `LiveLabel` per 5.3.
- [ ] New `components/app/CodeBlock.tsx`, `JsonView.tsx`, `PromptDiff.tsx`.
- [ ] New `components/app/RunTape.tsx`.
- [ ] `components/app/RunsTable.tsx`: rebuild on `DataTable` with the columns from 6.2.
- [ ] `components/app/ActionButton.tsx`: spinner-in-place pending state; report results through toasts; optional confirm dialog prop.
- [ ] Delete `components/app/PageParts.tsx` once phase 4 to 6 no longer import it (track with grep).

Acceptance:
- [ ] A scratch route (not committed) renders each component in its states: empty, loading, error, long content, narrow width.
- [ ] `JsonView` handles `null`, a 5,000-character string, nested arrays and an empty object; copy puts valid JSON on the clipboard.
- [ ] `PromptDiff` of two identical strings shows "No changes"; of a one-line change shows one `-` and one `+` line with correct line numbers on both sides.
- [ ] `RunTape` with 0, 2 and 100 runs: fixed width, correct tooltips, arrow-key movement, click opens the run.
- [ ] Table keyboard: one tab stop, `j`/`k` move, Enter opens, focus ring is the inset style.

### 8.5 Phase 4: run detail and runs list (the hero)

- [ ] `app/app/runs/[id]/page.tsx`: replace with the workspace layout from 6.3 (server fetch, then a client `TraceWorkspace`).
- [ ] New `components/app/trace/TraceWorkspace.tsx`, `SpanTree.tsx`, `SpanTimeline.tsx`, `SpanDetail.tsx`, `RunHeaderStrip.tsx`, `RunSummary.tsx`, `trace-model.ts` (build the tree from `parent_id`, compute bar geometry, find-in-trace).
- [ ] `components/app/SaveCaseForm.tsx`: move into a popover per 6.3.
- [ ] New server action `rerun` in `app/app/run-actions.ts` (validates the run id, reads the ticket from the run, posts a new run).
- [ ] New `app/app/runs/page.tsx` per 6.2, with `RunPeek.tsx` (sheet).
- [ ] `components/app/RefreshWhileActive.tsx`: pause when the tab is hidden; accept an interval.
- [ ] Skeletons: `RunPageSkeleton`, `RunsPageSkeleton`.

Acceptance:
- [ ] At 1366x600 the run page shows, without scrolling: status, all four spans with bars, and the result fields.
- [ ] Clicking a span changes the right pane and the URL (`?span=`); reloading keeps the selection; opening a second span does not move any row.
- [ ] Arrow keys walk the tree; Left and Right collapse and expand; `t` switches to Timeline, which shows an axis with ticks and fits the width.
- [ ] `/` find highlights matches in names and payloads and steps through them.
- [ ] The timing line shows queued, ran and in-spans, and the numbers reconcile with the header.
- [ ] Start a new run and watch it live: spans appear, the running bar grows, follow mode selects the newest span, selecting a span by hand stops follow, and nothing resets on each refresh.
- [ ] A failed run (force one, for example with a ticket that exceeds `max_steps` or by stopping the model) shows the error block first and marks the failing span and its ancestors.
- [ ] An eval run hides Save as case and shows the eval breadcrumb.
- [ ] Save as case: popover, optimistic "Saved as case", toast with View; a second attempt on the same run is not offered.
- [ ] `/app/runs`: filters change the URL; status chips show counts; Space peeks; the footer states the 100-run limit.
- [ ] At 390 wide: the outline is the page, tapping a span opens the detail sheet, nothing overflows horizontally.

### 8.6 Phase 5: agent, new version, eval

- [ ] New `app/app/agents/[id]/layout.tsx` (page bar, agent header, URL tabs) and segment pages: `page.tsx` (Overview), `versions/page.tsx`, `evals/page.tsx`, `cases/page.tsx`, `history/page.tsx`.
- [ ] New `components/app/agent/ReleasePanel.tsx`, `VersionsTable.tsx`, `VersionPeek.tsx`, `EvalsTable.tsx`, `CasesTable.tsx`, `HistoryTable.tsx`, `release-model.ts` (join versions with evals to derive the Gate column and the candidate state).
- [ ] New `app/app/agents/[id]/versions/new/page.tsx` and `components/app/agent/VersionEditor.tsx` (client; two panes, live diff, dirty guard).
- [ ] `app/app/release-actions.ts`: add `createVersionAndEval`; add `revalidatePath` for the new segments.
- [ ] Delete `components/app/VersionForm.tsx` (the dialog).
- [ ] New `app/app/agents/page.tsx` (list).
- [ ] `app/app/evals/[id]/page.tsx`: rebuild per 6.7. New `components/app/eval/VerdictBlock.tsx`, `WhatChanged.tsx`, `CasesGrid.tsx`, `CaseCompareSheet.tsx`.
- [ ] New `app/app/evals/page.tsx`: all evals across agents (fan-out over `GET /agents/{id}/evals`).
- [ ] Confirm dialogs for Promote and Roll back.

Acceptance:
- [ ] The agent Overview shows the live prompt without opening anything, and the release panel offers exactly one next action for each of the seven candidate states (drive each state through the real loop).
- [ ] Tabs are links: reload and back/forward keep the tab; counts in the tab labels are right.
- [ ] Versions: the Gate column matches the Evals tab for every version; row actions appear on hover and on keyboard focus; Roll back appears only when allowed and is confirmed.
- [ ] New version: the diff updates while typing; buttons are disabled with no changes; `Ctrl Enter` saves and starts the eval and lands on the running eval page; a failed eval start still leaves the version saved and says so.
- [ ] Eval page with the planted regression (remove a category from the prompt): the verdict block reads FAIL at a glance, "What changed" shows that prompt line removed, the regressed case is first and tinted, and its compare sheet shows the two answers side by side.
- [ ] Promote from a passing eval: confirm, toast with Undo, agent header shows the new live version.
- [ ] A stale passing eval shows the warn line and offers Re-run, not Promote.
- [ ] "1 case", not "1 cases", everywhere.

### 8.7 Phase 6: overview and metrics

- [ ] `components/app/WorkspaceHome.tsx` and `WorkspaceHomeSkeleton`: rebuild per 6.1 (the kit contract keeps the file and export names).
- [ ] New `components/app/RunComposer.tsx` (popover and sheet; replaces `RunForm.tsx`); wire the page-bar button and the `c` shortcut.
- [ ] New `components/app/ReleaseStatusTable.tsx`.
- [ ] `app/app/metrics/page.tsx`: rebuild per 6.8. New `components/app/LatencyStrip.tsx` (SVG).
- [ ] Delete `components/app/RunForm.tsx`, `components/app/PageParts.tsx`.
- [ ] `lib/product.ts`: update `emptyState` copy if it is used by the new first-run block.

Acceptance:
- [ ] At 1366x600 the Overview shows release status, the run tape and the stat tiles without scrolling. No greeting, no slogan.
- [ ] First-run state: sign in to a fresh demo, see the single block, load the sample agent, land on a populated Overview.
- [ ] `c` opens the composer from any page; `Ctrl Enter` runs; an empty ticket shows an inline error.
- [ ] With 2 runs the success tile reads "2 of 2", not "100%". Cost reads `$0` with its reason line, and "unknown" for a Gemini run with no price.
- [ ] Stop the API: Overview shows the error panel with Retry; the dev command shows only in development.
- [ ] Metrics: window control changes the URL and the tiles and table; the latency strip states that it covers the last 100 runs.

### 8.8 Phase 7: polish and guide

- [ ] Audit every page at 1366x600, 1920x1080, 1024x768 and 390x844.
- [ ] Reduced motion: no pulse, no stripe, no transitions.
- [ ] Keyboard-only pass through the full loop: run, trace, save as case, new version, eval, promote, roll back, metrics.
- [ ] Contrast check of `dim` on `surface` and `raised` (it is specified against `bg`).
- [ ] Screen reader pass on the span tree and the command palette.
- [ ] Rewrite `D:\chat\APP-UI-GUIDE.md` (or add `tracebase/docs/APP-UI.md` and point the guide at it, see section 10) from sections 2 to 5, 7 and 9 of this plan. Update the app paragraph of `tracebase/DESIGN.md` and the "App UI" row of `STATUS.md`.
- [ ] Remove the memory note that says dashboards must follow the old guide, or update it to point at the new one.

Acceptance: the do-not-do list in section 9 has zero violations on any `/app` screen.

### 8.9 Needs API work (separate track; nothing above depends on it)

| # | Change | Unlocks | Until then |
| --- | --- | --- | --- |
| 1 | `GET /runs`: cursor pagination, `status`, `since`/`until`, ticket search `q`, optional `include_evals` | Runs list beyond 100; server-side filters; palette search | Latest 100, client-side filter, stated in the footer |
| 2 | `GET /metrics/timeseries?days=&bucket=day[&agent_id=]`: per bucket runs, succeeded, failed, p50, p95, tokens, cost (null when unknown) | Charts on Metrics; sparklines and deltas on tiles; promotion markers | Run tape and latency strip from the last 100 runs |
| 3 | `GET /evals` (workspace-wide, newest first) and a per-version "latest eval" summary on `AgentDetail` | Evals index and release status without one request per agent | Fan-out over agents |
| 4 | SSE for run and eval progress (already planned for Day 5) | Live trace without polling | 1s `router.refresh()` |
| 5 | Record the actual messages and the model's response on LLM spans (today the input is `{step, messages: count}`) | A readable conversation view per LLM span; real find-in-trace over prompts | Summary tab states that contents aren't captured |
| 6 | Demo quota on the session or a `/me` field: runs used and limit | Sidebar quota meter; pre-emptive disabled Run button | Text only; the limit surfaces as an error toast |
| 7 | Optional `note` on a version (one-line change description) | A "why" column in Versions and in History | Hash and diff only |
| 8 | Cases: create without a run, update `expected`, delete | "Add case" and editing in the Cases tab | Save-from-run only |
| 9 | Per-case latency, tokens and cost on eval results, for both sides | Cost and latency columns in the eval grid | Category match only |
| 10 | `PATCH` or `POST /runs/{id}/cancel` | A Cancel button on a running run | No cancel control is drawn |

### 8.10 Files to delete at the end

| File or code | Replaced by |
| --- | --- |
| `components/app/PageParts.tsx` (`PageHeader`, `Section`, `StatStrip`, `EmptyState`) | `PageBar`, `Panel`, `Stat`, new `EmptyState` |
| `components/app/VersionForm.tsx` | `agent/VersionEditor.tsx` and the `versions/new` route |
| `components/app/RunForm.tsx` | `RunComposer.tsx` |
| `.rim-button*`, `.key-chip`, `--ease-press` in `globals.css`; `rim` variant; `components/ui/rim-button.tsx` if present | `primary` button, `Kbd` |
| `components/ui/card.tsx` | Delete only if nothing imports it after phase 6 |
| `WindowControl` in `metrics/page.tsx` | Segmented control (5.6) |

Not deleted: `lib/app-shell.ts` and everything in `components/landing/` (the landing page's illustrated app window), `components/ui/sidebar.tsx`.

---

## 9. Do not do

Patterns that make a dashboard look generated. Each one is either in the current app or one step away from it.

**Layout**
- No greeting or slogan as a page title ("Welcome back", "Every step recorded").
- No two-tone headings in the app.
- No description paragraph under a page title. If a screen needs explaining, it is the wrong screen; put the one sentence in the empty state.
- No left-column "title + blurb" section rows outside a settings page.
- No row of four stat cards as the default top of every page. Stats appear only where they answer the page's question.
- No bento grid of tiles. No card inside a card. No table inside a tinted rounded card.
- No inset "floating" content panel with margins and a shadow.
- No centred max-width column for data pages.

**Surface and colour**
- No gradients: not on buttons, text, borders, backgrounds or chart areas.
- No glow, no coloured shadow, no glassmorphism, no backdrop blur.
- No shadows on in-flow elements.
- No radius above 8px on in-flow elements; no pills except dots and avatars.
- No second accent hue; no purple; no per-span-type rainbow.
- No green or red on anything that is not an outcome (the prompt diff is the one stated exception).
- No tinted icon tiles (an icon in a rounded coloured square).
- No emoji as icons.

**Type**
- No uppercase, letter-spaced labels (the verdict chip is the one exception).
- No mono for measurements or prose. Mono is for identifiers and code.
- No text above 24px; no light weights.
- No centred text blocks outside the first-run state and dialogs.

**Controls**
- No skeuomorphic buttons (rim, bevel, keycap).
- No scale-on-press, no hover lift, no arrow that nudges on hover.
- No button that is really a link ("Versions and evals" with an arrow). Rows and breadcrumbs navigate.
- No stack of identical text buttons down a table column.
- No standing keyboard hints in the layout ("Press Ctrl B to..."). Hints live in tooltips, menus and the `?` sheet.
- No modal for anything longer than three fields.

**Data and honesty**
- No number that was not measured. No placeholder sparkline, no fake trend arrow, no "+12% vs last week" without a previous period from the API.
- No percentage over a tiny sample without the counts ("2 of 2", not "100%").
- No `$0.00000`. No `$0` for an unknown cost.
- No dash where the truth is "unknown" or "not captured"; say which.
- No decorative chart. No ring, gauge, radar or donut.
- No internal build language ("Day 3", "STUB", "F6") in the UI.
- No developer commands shown to users outside development.
- No UI for features the backend does not have (6.9).

**Motion and states**
- No entrance animation on page content; no staggered reveals; no counting-up numbers.
- No shimmer skeletons; no skeleton that differs in shape from the loaded page.
- No dashed-border empty state with a big icon.
- No toast for something already visible on screen.

---

## 10. Open decisions and what was not verified

**Decisions for the owner**

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Geist Sans in the app instead of Host Grotesk | Yes. If the answer is no, everything else in this plan still holds; only 3.3's family changes, and the 13px table text should then be 14px |
| 2 | Neutral primary button in the app while the landing and auth pages keep the accent CTA | Yes, and leave auth pages as they are. Aligning auth would change the kit and therefore Conduit |
| 3 | Where the new guide lives | Write `tracebase/docs/APP-UI.md` and reduce `D:\chat\APP-UI-GUIDE.md` to the parts both products share, since Conduit has not been reviewed against this direction |
| 4 | Light theme | Defer. Revisit after phase 7 with the starting values in 3.2 |
| 5 | Order of phases 4 to 6 | As written: the run page first, because it is the product |

**Not verified**

- The "New version" dialog and an expanded span were assessed from code; the screenshots of those states did not capture.
- Reference details come from public docs, changelogs and the BoardUI landing page, not from signed-in sessions of Vercel, Linear, Supabase, Resend, Langfuse, LangSmith or Braintrust. Geist's exact hex values, type sizes and shadow values are not published on the pages that were readable; the numbers in section 3 are this plan's own, shaped by Geist's role-per-step structure, not copies.
- Contrast ratios in 3.2 are estimates for the dark theme and must be measured in phase 7. Light values are untested.
- That Tailwind 4.3 utilities resolve scoped overrides of `--radius-*`, `--text-*` and `--color-*` inside `.app` should be confirmed with a five-minute spike at the start of phase 1 (it follows from utilities compiling to `var()`, but `--text-xl--line-height` in particular is worth checking). If a token does not scope, give it a new app-only name instead.
- `duration_ms` on a run was confirmed in `api/app/runs.py` as `finished_at - started_at`. The exact reason the root span is shorter was not traced.
- The structure of span `input` and `output` was confirmed only for the agent root, LLM and tool spans created in `api/app/runtime/agent.py`.
- No failed, cancelled or running run existed in the demo data, so those states were designed from the types, not observed.

**Sources**

- BoardUI: https://www.boardui.com/
- Vercel Geist: https://vercel.com/geist/introduction, https://vercel.com/geist/colors, https://vercel.com/geist/typography, https://vercel.com/geist/materials
- Vercel dashboard navigation: https://vercel.com/changelog/dashboard-navigation-redesign-rollout
- Vercel traces: https://vercel.com/changelog/traces-now-support-tree-and-waterfall-views
- Linear redesign: https://linear.app/now/how-we-redesigned-the-linear-ui
- Braintrust trace viewer: https://docs.braintrust.dev/observe/examine-traces
- Braintrust experiment comparison: https://www.braintrust.dev/docs/evaluate/compare-experiments
- Langfuse trace view: https://langfuse.com/changelog/2025-03-19-new-trace-view, https://langfuse.com/changelog/2025-03-21-table-peek-view, https://langfuse.com/changelog/2026-08-28-responsive-timeline, https://langfuse.com/docs/observability/features/agent-graphs
- LangSmith traces: https://docs.langchain.com/langsmith/view-traces
- Supabase design system: https://supabase.com/design-system, https://supabase.com/design-system/docs/ui-patterns/introduction
