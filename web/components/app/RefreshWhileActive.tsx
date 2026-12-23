"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/**
 * Re-renders the page while a run or eval is active: on each progress event from the
 * API's stream, or by polling once a second when streaming isn't available. Streams
 * end after a while with `event: reauth`; the next one goes through the web app again,
 * which checks the session before the API sends anything.
 */
export function RefreshWhileActive({ active, path }: { active: boolean; path: string }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    let poll: number | undefined;
    let refresh: number | undefined;
    let timeout: number | undefined;
    let source: EventSource | null = null;
    let closed = false;
    const fallback = () => {
      poll ??= window.setInterval(() => router.refresh(), 1000);
    };
    const stopPolling = () => {
      window.clearInterval(poll);
      poll = undefined;
    };
    if (typeof EventSource === "undefined") {
      fallback();
      return stopPolling;
    }

    const cleanup = () => {
      closed = true;
      source?.close();
      stopPolling();
      window.clearTimeout(timeout);
      window.clearTimeout(refresh);
    };
    const connect = () => {
      if (closed) return;
      const stream = new EventSource(path);
      source = stream;
      window.clearTimeout(timeout);
      timeout = window.setTimeout(fallback, 3000);
      stream.addEventListener("progress", () => {
        window.clearTimeout(timeout);
        stopPolling();
        // One server render can cover a burst of committed span updates.
        refresh ??= window.setTimeout(() => {
          refresh = undefined;
          router.refresh();
        }, 150);
      });
      stream.addEventListener("done", () => {
        cleanup();
        router.refresh();
      });
      stream.addEventListener("reauth", () => {
        // The stream reached its lifetime: open a fresh one now (the session is
        // checked again), and catch up on anything missed in between.
        stream.close();
        router.refresh();
        connect();
      });
      stream.onerror = fallback;
    };
    connect();
    return cleanup;
  }, [active, path, router]);
  return null;
}
