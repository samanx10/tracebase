"use client";

import { Download } from "lucide-react";

import { Button } from "@/components/ui/button";

/** Downloads `value` as a pretty JSON file, built in the browser from data the page has. */
export function DownloadJson({ value, filename, label }: { value: unknown; filename: string; label: string }) {
  return (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      onClick={() => {
        const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }));
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
      }}
    >
      <Download />
      {label}
    </Button>
  );
}
