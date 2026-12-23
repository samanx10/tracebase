"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Spinner } from "@/components/ui/spinner";
import { authClient } from "@/lib/auth-client";
import { DEMO_ERRORS, signInOutcome } from "@/lib/demo";

import { startDemo } from "./actions";

/** Starts the demo as soon as the page loads; a failure shows why, with a retry. */
export function DemoStart({ signedIn }: { signedIn: boolean }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  const start = useCallback(async () => {
    if (!signedIn) {
      const { error: signInError } = await authClient.signIn.anonymous();
      const outcome = signInOutcome(signInError);
      if (outcome !== "continue") {
        setError(DEMO_ERRORS[outcome]);
        return;
      }
    }
    const next = await startDemo();
    if ("error" in next) {
      setError(next.error);
      return;
    }
    router.replace(next.href);
  }, [router, signedIn]);

  useEffect(() => {
    // Once per page load, even when React runs effects twice in development.
    if (started.current) return;
    started.current = true;
    void start();
  }, [start]);

  if (error) {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="text-xl font-semibold tracking-tight text-fg">The demo didn&apos;t start</h1>
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
        <div className="flex flex-wrap items-center gap-4">
          <button
            type="button"
            onClick={() => {
              setError(null);
              void start();
            }}
            className="inline-flex h-11 items-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Try again
          </button>
          <Link href="/login" className="inline-flex min-h-11 items-center text-sm text-muted hover:text-fg">
            Sign in instead
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-3">
      <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-fg">
        <Spinner />
        Setting up your demo
      </h1>
      <p className="text-sm text-muted">
        A private sandbox with the sample IT triage agent. It runs on an offline model, so nothing you do costs
        anything, and it never sees your data.
      </p>
    </div>
  );
}
