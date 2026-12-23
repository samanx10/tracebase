/**
 * A line diff for prompts (the version editor's live diff and the version page's
 * multi-hunk comparison). Longest common subsequence over lines, then grouped into
 * hunks with a few lines of context, like `diff -u`. Pure, so node can test it.
 */

export type DiffLine = { kind: "same" | "add" | "del"; text: string; old?: number; new?: number };
export type Hunk = { oldStart: number; oldLines: number; newStart: number; newLines: number; lines: DiffLine[] };

// Prompts are at most 20,000 characters; past this many lines the LCS table gets big,
// so trim the common head and tail first (that usually leaves a small middle).
const MAX_CELLS = 4_000_000;

export function splitLines(text: string): string[] {
  if (text === "") return [];
  return text.replace(/\r\n?/g, "\n").split("\n");
}

export function diffLines(before: string, after: string): DiffLine[] {
  const a = splitLines(before);
  const b = splitLines(after);
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head += 1;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail += 1;
  const midA = a.slice(head, a.length - tail);
  const midB = b.slice(head, b.length - tail);
  const out: DiffLine[] = [];
  for (let i = 0; i < head; i += 1) out.push({ kind: "same", text: a[i], old: i + 1, new: i + 1 });

  if (midA.length * midB.length > MAX_CELLS) {
    // Too big to align: everything in the middle changed.
    midA.forEach((text, i) => out.push({ kind: "del", text, old: head + i + 1 }));
    midB.forEach((text, i) => out.push({ kind: "add", text, new: head + i + 1 }));
  } else {
    const n = midA.length;
    const m = midB.length;
    // lcs[i][j]: length of the LCS of midA[i:] and midB[j:].
    const lcs: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        lcs[i][j] = midA[i] === midB[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < n || j < m) {
      if (i < n && j < m && midA[i] === midB[j]) {
        out.push({ kind: "same", text: midA[i], old: head + i + 1, new: head + j + 1 });
        i += 1;
        j += 1;
      } else if (i < n && (j === m || lcs[i + 1][j] >= lcs[i][j + 1])) {
        // Deletions first, as diff -u shows a changed line.
        out.push({ kind: "del", text: midA[i], old: head + i + 1 });
        i += 1;
      } else {
        out.push({ kind: "add", text: midB[j], new: head + j + 1 });
        j += 1;
      }
    }
  }
  const offsetA = a.length - tail;
  const offsetB = b.length - tail;
  for (let k = 0; k < tail; k += 1) {
    out.push({ kind: "same", text: a[offsetA + k], old: offsetA + k + 1, new: offsetB + k + 1 });
  }
  return out;
}

/** Changed regions with `context` unchanged lines around each; nearby ones merge. */
export function hunks(lines: DiffLine[], context = 3): Hunk[] {
  const changed = lines.map((l, i) => (l.kind === "same" ? -1 : i)).filter((i) => i >= 0);
  if (!changed.length) return [];
  const ranges: [number, number][] = [];
  for (const i of changed) {
    const start = Math.max(0, i - context);
    const end = Math.min(lines.length - 1, i + context);
    const last = ranges[ranges.length - 1];
    if (last && start <= last[1] + 1) last[1] = Math.max(last[1], end);
    else ranges.push([start, end]);
  }
  return ranges.map(([start, end]) => {
    const slice = lines.slice(start, end + 1);
    const firstOld = slice.find((l) => l.old !== undefined)?.old;
    const firstNew = slice.find((l) => l.new !== undefined)?.new;
    const oldLines = slice.filter((l) => l.kind !== "add").length;
    const newLines = slice.filter((l) => l.kind !== "del").length;
    return {
      oldStart: firstOld ?? 0,
      oldLines,
      newStart: firstNew ?? 0,
      newLines,
      lines: slice,
    };
  });
}

export function diffStats(lines: DiffLine[]): { added: number; removed: number } {
  return {
    added: lines.filter((l) => l.kind === "add").length,
    removed: lines.filter((l) => l.kind === "del").length,
  };
}
