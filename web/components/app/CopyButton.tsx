"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

type CopyState = "idle" | "copied" | "failed";

/**
 * Copies `text` and says so, visibly and to screen readers. `label` names what is copied
 * ("token", "curl command") so several buttons on one screen stay distinguishable.
 */
export function CopyButton({ text, label, size = "sm" }: { text: string; label: string; size?: "sm" | "md" }) {
  const [state, setState] = useState<CopyState>("idle");

  useEffect(() => {
    // "failed" stays until the next click so it can be read.
    if (state !== "copied") return;
    const timer = setTimeout(() => setState("idle"), 2000);
    return () => clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      // navigator.clipboard is undefined on insecure origins; that throws here too.
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <>
      <Button type="button" size={size} onClick={copy} aria-label={`Copy ${label}`}>
        {state === "copied" ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
        {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy"}
      </Button>
      <span role="status" className="sr-only">
        {state === "copied" ? `Copied the ${label}.` : state === "failed" ? `Couldn't copy. Select the ${label} and copy it yourself.` : ""}
      </span>
    </>
  );
}
