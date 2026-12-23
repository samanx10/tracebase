"use client";

import { useId, useState } from "react";

import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { type ConnectionFields, parseConnectionString } from "@/lib/conduit";

/**
 * "Paste connection string": Conduit's Agents page copies one string
 * (`conduit-connect:v1:…`) that holds the gateway URL, web URL, client ID and secret.
 * It is parsed here, in the browser, and fills the form; the textarea has no name, so
 * the string itself is never submitted. Typing works too: it parses once it looks whole.
 */
export function PasteConnection({ onParsed, disabled }: { onParsed: (fields: ConnectionFields) => void; disabled?: boolean }) {
  const id = useId();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [filled, setFilled] = useState(false);

  function take(raw: string) {
    setFilled(false);
    if (!raw.trim()) {
      setValue("");
      setError(null);
      return;
    }
    const out = parseConnectionString(raw);
    if (out.ok) {
      onParsed(out.fields);
      // Don't keep the secret on screen once it is in the (masked) secret field.
      setValue("");
      setError(null);
      setFilled(true);
    } else {
      setValue(raw);
      setError(out.error);
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-md border border-dashed border-line-strong p-3">
      <Label htmlFor={`${id}-paste`}>Paste connection string</Label>
      <Textarea
        id={`${id}-paste`}
        value={value}
        disabled={disabled}
        rows={2}
        autoComplete="off"
        spellCheck={false}
        placeholder="conduit-connect:v1:…  (Conduit → Agents → Copy connection string)"
        aria-invalid={error ? true : undefined}
        aria-describedby={`${id}-paste-help`}
        className="min-h-14 border-line-strong bg-bg/60 font-mono text-xs"
        onChange={(e) => {
          const raw = e.target.value;
          // A paste lands whole; while typing, wait until it could be complete.
          if (/conduit-connect:v\d+:[A-Za-z0-9_-]{40,}={0,2}\s*$/.test(raw)) take(raw);
          else {
            setValue(raw);
            setFilled(false);
            setError(null);
          }
        }}
        onPaste={(e) => {
          e.preventDefault();
          take(e.clipboardData.getData("text"));
        }}
        onBlur={() => {
          if (value.trim()) take(value);
        }}
      />
      <p id={`${id}-paste-help`} role={error ? "alert" : "status"} className={error ? "text-xs text-danger" : "text-xs text-muted"}>
        {error ??
          (filled
            ? "Filled in the fields below from the connection string. Check them, then save."
            : "Fills in the fields below. It never leaves this browser until you save.")}
      </p>
    </div>
  );
}
