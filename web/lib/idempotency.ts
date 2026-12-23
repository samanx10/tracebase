type RandomSource = { randomUUID?: () => string; getRandomValues?: (array: Uint8Array<ArrayBuffer>) => unknown };

/**
 * A fresh Idempotency-Key for one submit. `crypto.randomUUID` exists only in secure
 * contexts (https or localhost), so a self-hosted server opened over plain http on a LAN
 * address falls back to `getRandomValues`, which browsers offer everywhere.
 */
export function newIdempotencyKey(source: RandomSource | undefined = globalThis.crypto): string {
  if (source && typeof source.randomUUID === "function") return source.randomUUID();
  if (source && typeof source.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    source.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}
