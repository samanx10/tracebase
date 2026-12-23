"use client";

import { useSyncExternalStore } from "react";

import { type ConnectionFields, connectionFromHash, parseConnectionString } from "@/lib/conduit";

// ---------------------------------------------------------------- a shared clock

let now = 0;
const clockListeners = new Set<() => void>();
let clock: number | undefined;

function subscribeClock(listener: () => void) {
  clockListeners.add(listener);
  if (clock === undefined) {
    now = Date.now();
    clock = window.setInterval(() => {
      now = Date.now();
      clockListeners.forEach((l) => l());
    }, 5_000);
  }
  return () => {
    clockListeners.delete(listener);
    if (!clockListeners.size && clock !== undefined) {
      window.clearInterval(clock);
      clock = undefined;
    }
  };
}

/** The time, updated every 5 s, for "3 min ago" labels. null while rendering on the server. */
export function useNow(): number | null {
  const value = useSyncExternalStore(
    subscribeClock,
    () => now || (now = Date.now()),
    () => 0,
  );
  return value || null;
}

// ---------------------------------------------------------------- #conduit= prefill

// What the page arrived with in its #conduit= fragment, read once. undefined: not read yet.
let arrived: ConnectionFields | null | undefined;
const prefillListeners = new Set<() => void>();

function readArrival(): ConnectionFields | null {
  if (arrived === undefined) {
    const raw = connectionFromHash(window.location.hash);
    const parsed = raw ? parseConnectionString(raw) : null;
    arrived = parsed && parsed.ok ? parsed.fields : null;
    if (raw) {
      // The secret was only ever in the fragment (never sent to a server); take it out
      // of the address bar and history too, keeping the #conduit anchor.
      window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}#conduit`);
    }
  }
  return arrived;
}

function subscribePrefill(listener: () => void) {
  prefillListeners.add(listener);
  return () => prefillListeners.delete(listener);
}

/**
 * Conduit's "Open in Tracebase" deep link, `/app/settings#conduit=<connection string>`:
 * the fields it carries, parsed in the browser, or null. `enabled` false ignores it.
 */
export function useConduitPrefill(enabled: boolean): ConnectionFields | null {
  const fields = useSyncExternalStore(subscribePrefill, readArrival, () => null);
  return enabled ? fields : null;
}

/** Once the prefilled connection is saved (or discarded), forget it. */
export function consumeConduitPrefill() {
  if (arrived) {
    arrived = null;
    prefillListeners.forEach((l) => l());
  }
}
