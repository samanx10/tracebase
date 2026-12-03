"use client";

import { CircleCheckIcon, InfoIcon, Loader2Icon, OctagonXIcon, TriangleAlertIcon } from "lucide-react";
import { Toaster as Sonner, type ToasterProps } from "sonner";

/**
 * Toasts (plan 5.11): bottom right, 360px, level-2 elevation, 13px. Dark-only app, so no
 * theme switching. The toaster portals under <body>, hence the `app` class for tokens.
 */
const Toaster = (props: ToasterProps) => (
  <Sonner
    theme="dark"
    position="bottom-right"
    className="toaster group app"
    icons={{
      success: <CircleCheckIcon className="size-4 text-pass" />,
      info: <InfoIcon className="size-4 text-muted" />,
      warning: <TriangleAlertIcon className="size-4 text-warn" />,
      error: <OctagonXIcon className="size-4 text-fail" />,
      loading: <Loader2Icon className="size-4 animate-spin text-muted" />,
    }}
    toastOptions={{
      classNames: {
        toast:
          "app !w-[360px] !rounded-md !border !border-line-strong !bg-raised !text-13 !text-fg !shadow-[0_8px_24px_-8px_rgb(0_0_0/0.6)] !font-[family-name:var(--font-app)]",
        description: "!text-muted",
        actionButton: "!bg-fg !text-bg !rounded-sm !text-xs !font-medium",
        cancelButton: "!bg-surface !text-muted !rounded-sm",
      },
    }}
    {...props}
  />
);

export { Toaster };
