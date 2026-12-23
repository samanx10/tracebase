/**
 * Case import on the web side: recognising what someone pasted or uploaded, counting
 * rows before sending, and the template files people download to fill in. The API
 * (POST /agents/{id}/cases/import) does the real validation and reports per row; this
 * only catches what's obviously wrong early. Pure, so node can test it.
 */

import type { OutputPreset } from "./runs.ts";

export type ImportFormat = "jsonl" | "csv" | "lines";

export const MAX_IMPORT_ROWS = 500;
export const MAX_IMPORT_BYTES = 2_000_000;

/** RFC 4180 CSV: quoted fields, doubled quotes, CRLF or LF, a BOM at the start. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  let i = text.charCodeAt(0) === 0xfeff ? 1 : 0;
  for (; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          quoted = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"' && cell === "") {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (quoted) throw new Error("A quoted cell is never closed.");
  if (cell !== "" || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c.trim() !== ""));
}

/** jsonl when every non-empty line is a JSON object, csv when the first row has an
 * `input` column, else one input per line. A file's extension wins when given. */
export function detectFormat(text: string, filename?: string | null): ImportFormat {
  const ext = filename?.toLowerCase().split(".").pop();
  if (ext === "jsonl" || ext === "ndjson") return "jsonl";
  if (ext === "csv") return "csv";
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (lines.length && lines.every((l) => l.trimStart().startsWith("{"))) return "jsonl";
  const header = lines[0]?.toLowerCase().split(",").map((h) => h.trim().replace(/^"|"$/g, ""));
  if (header?.includes("input") || header?.includes("ticket")) return "csv";
  return "lines";
}

/** Rows the API will see (not counting a CSV header). Null when the CSV can't be read. */
export function countRows(text: string, format: ImportFormat): number | null {
  if (format === "csv") {
    try {
      return Math.max(0, parseCsv(text).length - 1);
    } catch {
      return null;
    }
  }
  return text.split(/\r?\n/).filter((l) => l.trim()).length;
}

/** A first problem worth saying before upload, or null. */
export function precheck(text: string, format: ImportFormat): string | null {
  if (!text.trim()) return "Nothing to import yet.";
  if (new TextEncoder().encode(text).length > MAX_IMPORT_BYTES) return "That's over 2 MB. Split it into smaller files.";
  const rows = countRows(text, format);
  if (rows === null) return "This CSV has a quoted cell that's never closed.";
  if (rows === 0) return format === "csv" ? "The CSV has a header but no rows." : "Nothing to import yet.";
  if (rows > MAX_IMPORT_ROWS) return `${rows} rows. Import at most ${MAX_IMPORT_ROWS} at a time.`;
  return null;
}

function csvCell(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

export function toCsv(rows: string[][]): string {
  return rows.map((r) => r.map(csvCell).join(",")).join("\n") + "\n";
}

/**
 * A file to fill in, shaped for the agent's output contract: triage cases name the
 * category; JSON cases get one `$.field` column per top-level property of the schema.
 */
export function templateCsv(preset: OutputPreset, schema?: Record<string, unknown> | null): string {
  if (preset === "triage") {
    return toCsv([
      ["name", "input", "expected_category", "must_call", "must_not_call"],
      ["VPN login fails", "I can't connect to the VPN. It says authentication failed.", "network", "search_runbooks", ""],
      ["Locked account", "My account is locked after too many failed logins.", "access", "", "reset_password"],
    ]);
  }
  if (preset === "json") {
    const props = schemaFields(schema);
    return toCsv([
      ["name", "input", ...props.map(fieldPath)],
      ["Example", "The text to extract from", ...props.map(() => "")],
    ]);
  }
  return toCsv([
    ["name", "input", "expectations"],
    ["Mentions the due date", "When is invoice INV-5512 due?", JSON.stringify({ checks: [{ path: "$", op: "contains", value: "2027" }] })],
  ]);
}

/** The top-level properties of a JSON Schema the templates name (at most 8), or a placeholder. */
function schemaFields(schema?: Record<string, unknown> | null): string[] {
  const props = schema && typeof schema.properties === "object" && schema.properties ? Object.keys(schema.properties as Record<string, unknown>) : [];
  return props.length ? props.slice(0, 8) : ["field"];
}

/** `$.name`, or `$['odd name']` when the name isn't a plain identifier. */
function fieldPath(name: string): string {
  return /^[A-Za-z_][A-Za-z0-9_-]*$/.test(name) ? `$.${name}` : `$['${name}']`;
}

/** The JSONL counterpart of templateCsv: JSON cases check that each schema field is present. */
export function templateJsonl(preset: OutputPreset, schema?: Record<string, unknown> | null): string {
  const rows =
    preset === "triage"
      ? [
          { name: "VPN login fails", input: "I can't connect to the VPN.", expected_category: "network", must_call: ["search_runbooks"] },
          { name: "Locked account", input: "My account is locked.", expectations: { checks: [{ path: "$.category", op: "equals", value: "access" }] } },
        ]
      : preset === "json"
        ? [
            {
              name: "Example",
              input: "The text to extract from",
              expectations: { checks: schemaFields(schema).map((field) => ({ path: fieldPath(field), op: "exists" })) },
            },
          ]
        : [{ name: "Example", input: "A question", expectations: { checks: [{ path: "$", op: "contains", value: "answer" }] } }];
  return rows.map((r) => JSON.stringify(r)).join("\n") + "\n";
}
