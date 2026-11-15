// Navigation of the product window drawn in the hero. It mirrors the planned
// sections of the app (steps F1 to F11); the window itself is an illustration.

export type AppNavIcon = "overview" | "agents" | "runs" | "cases" | "evals" | "gates" | "metrics" | "spend";

export type AppNavItem = {
  label: string;
  icon: AppNavIcon;
  active?: boolean;
  /** Small mono count on the right. */
  count?: string;
  /** A gate is currently blocking a candidate. FAIL semantics. */
  blocked?: boolean;
};

export type AppNavGroup = { title: string; items: AppNavItem[] };

export const appWorkspace = "demo-workspace";

export const appNav: AppNavGroup[] = [
  {
    title: "Project",
    items: [
      { label: "Overview", icon: "overview" },
      { label: "Agents", icon: "agents" },
      { label: "Runs", icon: "runs", active: true },
      { label: "Cases", icon: "cases", count: "25" },
      { label: "Evals", icon: "evals" },
      { label: "Gates", icon: "gates", blocked: true },
    ],
  },
  {
    title: "Observe",
    items: [
      { label: "Metrics", icon: "metrics" },
      { label: "Spend", icon: "spend" },
    ],
  },
];
