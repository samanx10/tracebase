"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Fragment, type ReactNode, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";

import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { crumbsFor } from "@/lib/breadcrumbs";

/** Where pages put their header actions (PageBarActions). */
export const PAGE_BAR_ACTIONS_ID = "page-bar-actions";

/**
 * The bar above every /app page: where you are (breadcrumb), the page's actions, and
 * whatever the shell adds on the right (the command palette button).
 */
export function PageBar({ names, trailing }: { names: Record<string, string>; trailing?: ReactNode }) {
  const pathname = usePathname();
  const crumbs = crumbsFor(pathname, names);
  return (
    <div className="flex min-w-0 flex-1 items-center gap-3">
      <Breadcrumb className="min-w-0 flex-1">
        <BreadcrumbList className="flex-nowrap gap-1.5 text-13 text-muted sm:gap-1.5">
          {crumbs.map((crumb, i) => (
            <Fragment key={`${i}-${crumb.label}`}>
              {i > 0 ? <BreadcrumbSeparator className="text-faint" /> : null}
              <BreadcrumbItem className={i === crumbs.length - 1 ? "min-w-0" : "hidden shrink-0 sm:inline-flex"}>
                {crumb.href ? (
                  <BreadcrumbLink asChild className="rounded-xs hover:text-fg">
                    <Link href={crumb.href}>{crumb.label}</Link>
                  </BreadcrumbLink>
                ) : (
                  <BreadcrumbPage className="truncate text-fg">{crumb.label}</BreadcrumbPage>
                )}
              </BreadcrumbItem>
            </Fragment>
          ))}
        </BreadcrumbList>
      </Breadcrumb>
      <div id={PAGE_BAR_ACTIONS_ID} className="flex shrink-0 items-center gap-2 empty:hidden" />
      {trailing}
    </div>
  );
}

/**
 * Renders its children in the page bar's action area, so a page's main buttons stay in
 * view while it scrolls. Usage, from any /app page: <PageBarActions><Button/></PageBarActions>
 */
export function PageBarActions({ children }: { children: ReactNode }) {
  // The bar is rendered by the shell before any page, so the target exists on the client.
  const target = useSyncExternalStore(
    noSubscription,
    () => document.getElementById(PAGE_BAR_ACTIONS_ID),
    () => null,
  );
  return target ? createPortal(children, target) : null;
}

const noSubscription = () => () => {};
