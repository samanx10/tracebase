export function apiErrorMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail.trim() || null;
  if (!Array.isArray(detail)) return null;
  const messages: string[] = [];
  for (const item of detail) {
    if (typeof item !== "object" || item === null || !("msg" in item) || typeof item.msg !== "string") continue;
    const location: unknown = "loc" in item ? item.loc : null;
    const field = Array.isArray(location)
      ? location.filter((part): part is string | number => typeof part === "string" || typeof part === "number")
        .filter((part) => !["body", "query", "path"].includes(String(part))).join(".")
      : "";
    messages.push(field ? `${field} ${item.msg}` : item.msg);
    if (messages.length === 3) break;
  }
  return messages.join(". ") || null;
}
