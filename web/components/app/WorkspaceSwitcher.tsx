"use client";

import { Check, ChevronsUpDown, Plus, UserPlus } from "lucide-react";
import Link from "next/link";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SidebarMenuButton } from "@/components/ui/sidebar";
import { ROLE_LABEL, type MemberRole } from "@/lib/roles";

type Workspace = { id: string; name: string; role: MemberRole };

/** The project you're in, and the others you belong to. Switching reloads /app. */
export function WorkspaceSwitcher({
  current,
  workspaces,
  switchTo,
}: {
  current: Workspace;
  workspaces: Workspace[];
  switchTo: (form: FormData) => Promise<void>;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton
          className="h-auto py-1.5 data-[state=open]:bg-sidebar-accent"
          aria-label={`Project: ${current.name}. Switch project`}
        >
          <span className="grid flex-1 text-left leading-tight">
            <span className="truncate text-13 text-fg">{current.name}</span>
            <span className="truncate text-2xs text-muted">{ROLE_LABEL[current.role]}</span>
          </span>
          <ChevronsUpDown className="ml-auto size-3.5 text-muted" />
        </SidebarMenuButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="bottom" align="start" className="w-(--radix-dropdown-menu-trigger-width) min-w-56">
        <DropdownMenuLabel className="text-2xs tracking-wider text-dim uppercase">Projects</DropdownMenuLabel>
        {workspaces.map((ws) => (
          <form key={ws.id} action={switchTo}>
            <input type="hidden" name="organizationId" value={ws.id} />
            <DropdownMenuItem asChild>
              <button type="submit" className="w-full" aria-current={ws.id === current.id ? "true" : undefined}>
                <span className="min-w-0 flex-1 truncate text-left">{ws.name}</span>
                {ws.id === current.id ? <Check aria-label="Current project" className="size-3.5" /> : null}
              </button>
            </DropdownMenuItem>
          </form>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/app/settings#members">
            <UserPlus />
            Invite people
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href="/onboarding?step=new">
            <Plus />
            New project
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
