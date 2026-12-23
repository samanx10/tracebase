import { BookOpen, Bot, ChartColumn, ExternalLink, LayoutDashboard, ListTree, Plus, Settings, Waypoints } from "lucide-react";
import Link from "next/link";
import { type ReactNode, Suspense } from "react";

import { signOut } from "@/app/app/actions";
import { switchWorkspace } from "@/app/app/members-actions";
import { CommandPalette } from "@/components/app/CommandPalette";
import { PageBar } from "@/components/app/PageBar";
import { NavLink, UserMenu } from "@/components/app/SidebarNav";
import { WorkspaceSwitcher } from "@/components/app/WorkspaceSwitcher";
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
import { Toaster } from "@/components/ui/sonner";
import { externalHref } from "@/lib/breadcrumbs";
import { getCurrentUser } from "@/lib/session";
import { shellAgents, shellConduit } from "@/lib/shell-data";
import { site } from "@/lib/site";
import { userWorkspaces } from "@/lib/workspace";

/**
 * Tracebase's /app frame (kit contract): an inset shell, thred-style. The sidebar sits
 * on the canvas; each page is a raised panel. Anything that reads the session or the
 * API streams in behind Suspense, so the frame itself renders immediately.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SidebarProvider className="app">
      <Sidebar variant="inset" role="navigation" aria-label="Workspace">
        <SidebarHeader className="gap-2 px-3 pt-4">
          <Link href="/app" className="flex items-center gap-2.5 rounded-md px-1 py-1">
            <LogoMark className="size-7" />
            <span className="text-sm font-medium tracking-[-0.02em] text-fg">Tracebase</span>
          </Link>
          <SidebarMenu>
            <SidebarMenuItem>
              <Suspense fallback={<SidebarMenuSkeleton />}>
                <Workspaces />
              </Suspense>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>

        <SidebarContent className="px-1">
          <SidebarGroup>
            <SidebarGroupLabel className="text-2xs tracking-wider text-dim uppercase">Workspace</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                <NavLink href="/app" exact icon={<LayoutDashboard />} label="Overview" />
                <NavLink href="/app/runs" icon={<ListTree />} label="Runs" />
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
                <NavLink href="/app/agents/new" exact icon={<Plus />} label="New agent" />
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>

          <Suspense fallback={null}>
            <Resources />
          </Suspense>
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
          <Suspense fallback={<div className="flex-1" />}>
            <PageBarWithNames />
          </Suspense>
        </header>
        <div id="main" className="mx-auto w-full max-w-6xl flex-1 px-5 py-8 md:px-10 md:py-10">
          {children}
        </div>
      </SidebarInset>
      <Toaster />
    </SidebarProvider>
  );
}

async function Workspaces() {
  const user = await getCurrentUser();
  if (!user) return null;
  if (user.isDemo || !user.workspaceId) {
    return <span className="block truncate px-2 text-xs text-muted">{user.isDemo ? "Demo workspace" : "No project yet"}</span>;
  }
  const workspaces = await userWorkspaces(user.id);
  const current = workspaces.find((w) => w.id === user.workspaceId) ?? {
    id: user.workspaceId,
    name: user.workspaceName ?? "Project",
    role: user.workspaceRole === "demo" ? "member" : user.workspaceRole,
  };
  return <WorkspaceSwitcher current={current} workspaces={workspaces} switchTo={switchWorkspace} />;
}

async function PageBarWithNames() {
  const user = await getCurrentUser();
  const agents = user?.workspaceId ? await shellAgents() : [];
  return (
    <PageBar
      names={Object.fromEntries(agents.map((a) => [a.id, a.name]))}
      trailing={
        user?.workspaceId ? (
          <CommandPalette agents={agents.map(({ id, name, live_version }) => ({ id, name, live_version }))} />
        ) : null
      }
    />
  );
}

/**
 * Links out: back to Conduit when this project is connected to one with a web address,
 * and the source repository when it is public. Nothing at all when neither applies.
 */
async function Resources() {
  const user = await getCurrentUser();
  const conduit = user?.workspaceId && !user.isDemo ? await shellConduit() : null;
  const conduitHref = conduit?.connected ? externalHref(conduit.web_url) : null;
  if (!conduitHref && !site.links.github) return null;
  return (
    <SidebarGroup className="mt-auto">
      <SidebarGroupLabel className="text-2xs tracking-wider text-dim uppercase">Resources</SidebarGroupLabel>
      <SidebarGroupContent>
        <SidebarMenu>
          {conduitHref ? (
            <NavLink
              href={`${conduitHref}/app`}
              external
              icon={<Waypoints />}
              label="Conduit"
              trailing={<ExternalLink aria-hidden="true" className="ml-auto size-3 text-dim" />}
            />
          ) : null}
          {site.links.github ? (
            <NavLink href={site.links.github} external icon={<BookOpen />} label="Source and docs" />
          ) : null}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  );
}

async function AgentLinks() {
  const user = await getCurrentUser();
  if (!user?.workspaceId) return null;
  const agents = await shellAgents();
  if (agents.length === 0) {
    return <SidebarMenuItem className="px-2 text-xs text-dim">No agents yet</SidebarMenuItem>;
  }
  return agents.map((agent) => (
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
