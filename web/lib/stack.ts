// What Tracebase is built on, and the job each piece does. These are not customers.
// The model is whatever the workspace brings a key for; no one vendor is required.
export type StackItem = { name: string; role: string };

export const stack: StackItem[] = [
  { name: "Any model", role: "Anthropic, OpenAI-compatible, Gemini, local" },
  { name: "Postgres", role: "queue + trace store" },
  { name: "Containers", role: "runtime" },
  { name: "FastAPI", role: "API" },
  { name: "MCP", role: "tools" },
];
