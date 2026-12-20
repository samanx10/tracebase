// Keep the comparison linear even for 20,000-character prompts. Multiple edits
// share one replacement range, including the unchanged words between them.
export function promptChange(live: string, saved: string) {
  if (live === saved) return null;
  const before = live.split(/(\s+|[|,;:])/);
  const after = saved.split(/(\s+|[|,;:])/);
  const length = Math.min(before.length, after.length);
  let start = 0;
  let end = 0;
  while (start < length && before[start] === after[start]) start++;
  while (end < length - start && before.at(-1 - end) === after.at(-1 - end)) end++;

  return {
    prefix: (start > 10 ? "…" : "") + before.slice(Math.max(0, start - 10), start).join(""),
    removed: before.slice(start, before.length - end).join(""),
    added: after.slice(start, after.length - end).join(""),
    suffix: before.slice(before.length - end, before.length - end + 10).join("") + (end > 10 ? "…" : ""),
  };
}
