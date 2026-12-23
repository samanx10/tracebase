import type { Metadata } from "next";

import { AppShell } from "@/components/app/AppShell";
import { site } from "@/lib/site";

// A string title here would drop the root's template for every page below it
// ("Agent" instead of "Agent | Tracebase"), so this layout restates it.
export const metadata: Metadata = {
  title: { default: "App", template: `%s | ${site.name}` },
  robots: { index: false },
};

/**
 * Protected shell. The frame (sidebar, header, account menu) is product-owned:
 * components/app/AppShell. Each page also checks the session itself (lib/session.ts).
 */
export default function AppLayout({ children }: LayoutProps<"/app">) {
  return <AppShell>{children}</AppShell>;
}
