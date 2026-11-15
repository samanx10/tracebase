/** PASS / FAIL. The only place green and red appear. */
export function VerdictChip({ status, size = "sm" }: { status: "PASS" | "FAIL"; size?: "sm" | "lg" }) {
  const tone = status === "PASS" ? "border-pass/35 bg-pass/10 text-pass" : "border-fail/35 bg-fail/10 text-fail";
  const dot = status === "PASS" ? "bg-pass" : "bg-fail";
  const dims = size === "lg" ? "h-7 gap-2 px-2.5 text-xs" : "h-5 gap-1.5 px-1.5 text-2xs";
  return (
    <span className={`inline-flex shrink-0 items-center rounded-xs border font-mono font-medium tracking-wider ${tone} ${dims}`}>
      <span aria-hidden="true" className={`size-1.5 rounded-full ${dot}`} />
      {status}
    </span>
  );
}
