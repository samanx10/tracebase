/**
 * Product-specific values for the shared auth kit. This is the only kit file that
 * differs between Tracebase and Conduit; everything else is copied verbatim.
 */
export const product = {
  name: "Tracebase",
  /** What a user's workspace is called in this product. */
  workspaceNoun: "project",
  /** JWT claim carrying the workspace slug (the API reads the same claim). */
  workspaceClaim: "project",
  /** `aud` on JWTs minted for this product's FastAPI service. */
  apiAudience: "tracebase-api",
  /** Auth workspace marker for demos. API data is isolated by anonymous identity. */
  demoWorkspace: "demo",
  onboarding: {
    nameStep: {
      title: "Name your project",
      description: "A project holds your agents, their versions, runs and eval cases.",
      placeholder: "IT triage",
    },
    sampleStep: {
      title: "Load the sample agent",
      description:
        "An IT triage agent that searches runbooks and returns a structured verdict. Run it, read the trace, then try to break it.",
      action: "Load sample agent",
    },
  },
  emptyState: {
    title: "No agents yet",
    description: "Load the sample IT triage agent to see a run, its trace and its cost.",
    action: "Load sample agent",
  },
} as const;
