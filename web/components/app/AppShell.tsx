import { BookOpen, Bot, ChartColumn, LayoutDashboard, Settings } from "lucide-react";
import Link from "next/link";
import { type ReactNode, Suspense } from "react";

import { signOut } from "@/app/app/actions";
import { NavLink, UserMenu } from "@/components/app/SidebarNav";
import { Kbd } from "@/components/ui/kbd";
import { Separator } from "@/components/ui/separator";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuItem,
  SidebarMenuSkeleton,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { LogoMark } from "@/components/ui/Logo";
import { apiGet } from "@/lib/api";
import type { Agent } from "@/lib/runs";
import { getCurrentUser } from "@/lib/session";
import { site } from "@/lib/site";

/**
 * Tracebase's /app frame (kit contract): an inset shell, thred-style. The sidebar sits
 * on the canvas; each page is a raised panel. Anything that reads the session or the
 * API streams in behind Suspense, so the frame itself renders immediately.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SidebarProvider className="app">
      <Sidebar variant="inset" role="navigation" aria-label="Workspace">
        <SidebarHeader className="px-3 pt-4">
          <Link href="/app" className="flex items-center gap-2.5 rounded-md px-1 py-1">
            <LogoMark className="size-7" />
            <span className="grid leading-tight">
              <span className="text-sm font-medium tracking-[-0.02em] text-fg">Tracebase</span>
              <Suspense fallback={<span className="h-4 w-24 rounded-xs bg-raised" />}>
                <WorkspaceName />
              </Suspense>
            </span>
          </Link>
        </SidebarHeader>

        <SidebarContent className="px-1">
          <SidebarGroup>
            <SidebarGroupLabel className="text-2xs tracking-wider text-dim uppercase">Workspace</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <NavLink href="/app" exact icon={<LayoutDashboard />} label="Overview" />
                <NavLink href="/app/metrics" icon={<ChartColumn />} label="Metrics" />
                <NavLink href="/app/settings" icon={<Settings />} label="Settings" />
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>

          <SidebarGroup>
            <SidebarGroupLabel className="text-2xs tracking-wider text-dim uppercase">Agents</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <Suspense
                  fallback={
                    <SidebarMenuItem>
                      <SidebarMenuSkeleton showIcon />
                    </SidebarMenuItem>
                  }
                >
                  <AgentLinks />
                </Suspense>
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>

          <SidebarGroup className="mt-auto">
            <SidebarGroupLabel className="text-2xs tracking-wider text-dim uppercase">Resources</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <NavLink href={site.links.github} external icon={<BookOpen />} label="Source and docs" />
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>

        <SidebarFooter className="p-3">
          <SidebarMenu>
            <SidebarMenuItem>
              <Suspense fallback={<SidebarMenuSkeleton showIcon />}>
                <AccountMenu />
              </Suspense>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
      </Sidebar>

      <SidebarInset className="bg-surface md:border md:border-line md:shadow-[0_1px_0_rgb(255_255_255/0.03)_inset,0_20px_50px_-30px_rgb(0_0_0/0.8)]">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-4">
          <SidebarTrigger className="-ml-1 text-muted" />
          <Separator orientation="vertical" className="mx-1 data-[orientation=vertical]:h-4" />
          <span className="flex items-center gap-1.5 text-xs text-muted">
            Press <Kbd>Ctrl</Kbd>
            <Kbd>B</Kbd> to toggle the sidebar
          </span>
        </header>
        <div id="main" className="mx-auto w-full max-w-6xl flex-1 px-5 py-8 md:px-10 md:py-10">
          {children}
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}

async function WorkspaceName() {
  const user = await getCurrentUser();
  return <span className="truncate text-xs text-muted">{user?.isDemo ? "Demo workspace" : (user?.workspaceName ?? "")}</span>;
}

async function AgentLinks() {
  const user = await getCurrentUser();
  if (!user?.workspaceId) return null;
  const result = await apiGet<{ agents: Agent[] }>("/agents");
  if (!result.ok || result.data.agents.length === 0) {
    return <SidebarMenuItem className="px-2 text-xs text-dim">No agents yet</SidebarMenuItem>;
  }
  return result.data.agents.map((agent) => (
    <NavLink
      key={agent.id}
      href={`/app/agents/${agent.id}`}
      icon={<Bot />}
      label={agent.name}
      trailing={<span className="ml-auto font-mono text-2xs text-muted">v{agent.live_version}</span>}
    />
  ));
}

async function AccountMenu() {
  const user = await getCurrentUser();
  if (!user) return null;
  return (
    <UserMenu
      name={user.isDemo ? "Demo session" : user.name}
      detail={user.isDemo ? "Sample data only" : (user.email ?? "")}
      image={user.image}
      signOut={signOut}
    />
  );
}
