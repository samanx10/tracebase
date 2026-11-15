// What Tracebase is built on, and the job each piece does. These are not customers.
export type StackItem = { name: string; role: string };

export const stack: StackItem[] = [
  { name: "Vertex AI Gemini", role: "model" },
  { name: "Postgres", role: "queue + trace store" },
  { name: "Cloud Run", role: "runtime" },
  { name: "FastAPI", role: "API" },
  { name: "MCP", role: "tools" },
];
