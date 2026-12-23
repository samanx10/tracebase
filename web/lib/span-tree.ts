/**
 * The run page's span tree: spans in depth-first order (children right after their
 * parent, siblings by sequence), each with its depth from `parent_id`. Pure, so node
 * can test it.
 */

export type TreeSpan = { id: string; parent_id: string | null; seq: number };

export function spanTree<T extends TreeSpan>(spans: T[]): { span: T; depth: number }[] {
  const byId = new Map(spans.map((s) => [s.id, s]));
  const children = new Map<string | null, T[]>();
  for (const span of spans) {
    // A parent that isn't in the list (or a span naming itself) is treated as a root.
    const parent = span.parent_id && span.parent_id !== span.id && byId.has(span.parent_id) ? span.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), span]);
  }
  for (const list of children.values()) list.sort((a, b) => a.seq - b.seq);
  const out: { span: T; depth: number }[] = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number) => {
    for (const span of children.get(parent) ?? []) {
      if (seen.has(span.id)) continue; // a cycle in bad data: show each span once
      seen.add(span.id);
      out.push({ span, depth });
      walk(span.id, depth + 1);
    }
  };
  walk(null, 0);
  // Spans caught in a cycle never hang off a root; list them at the top level.
  for (const span of [...spans].sort((a, b) => a.seq - b.seq)) {
    if (!seen.has(span.id)) {
      seen.add(span.id);
      out.push({ span, depth: 0 });
    }
  }
  return out;
}

/** The span id in a `#span-<id>` location hash, if any. */
export function spanFromHash(hash: string): string | null {
  const match = /^#span-([A-Za-z0-9_-]{1,64})$/.exec(hash);
  return match ? match[1] : null;
}
