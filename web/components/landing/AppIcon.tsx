import type { AppNavIcon } from "@/lib/app-shell";

// One stroke weight, one grid (14px), drawn for the product window's sidebar.
const paths: Record<AppNavIcon, string> = {
  overview: "M2.5 2.5h3.5v3.5H2.5zM8 2.5h3.5v3.5H8zM2.5 8h3.5v3.5H2.5zM8 8h3.5v3.5H8z",
  agents: "M7 1.8l4.5 2.6v5.2L7 12.2 2.5 9.6V4.4zM7 7l4.5-2.6M7 7v5.2M7 7L2.5 4.4",
  runs: "M2 3.5h10M4.5 7h5M7 10.5h5",
  cases: "M3.5 2h7v10.5L7 10.2l-3.5 2.3z",
  evals: "M2.5 7.5l2.8 2.8L11.5 4",
  gates: "M2.5 12V2M11.5 12V2M2.5 5h9M2.5 9h9",
  metrics: "M2.5 11.5V8M7 11.5v-9M11.5 11.5V5.5",
  spend: "M7 1.8v10.4M9.8 4.2H5.9a1.6 1.6 0 000 3.2h2.2a1.6 1.6 0 010 3.2H4",
};

export function AppIcon({ name, className = "size-3.5" }: { name: AppNavIcon; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 14 14"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 ${className}`}
    >
      <path d={paths[name]} />
    </svg>
  );
}
