/**
 * The one-click demo (/demo): an anonymous session, the sample agent, then the agent's
 * page with its run form filled in and focused. Kept free of server imports for tests.
 */

/** Better Auth's answer when a demo session tries to start another one. */
export const ALREADY_ANONYMOUS = "ANONYMOUS_USERS_CANNOT_SIGN_IN_AGAIN_ANONYMOUSLY";

/** Where the demo lands: the sample agent, run form prefilled (W6's `?run=prefill`). */
export function demoLanding(agentId: string): string {
  return `/app/agents/${encodeURIComponent(agentId)}?run=prefill`;
}

export type SignInOutcome = "continue" | "rate_limited" | "failed";

/** What to do after `signIn.anonymous()`: carry on, or explain why not. */
export function signInOutcome(error: { code?: string; status?: number } | null | undefined): SignInOutcome {
  if (!error || error.code === ALREADY_ANONYMOUS) return "continue";
  if (error.status === 429) return "rate_limited";
  return "failed";
}

export const DEMO_ERRORS: Record<Exclude<SignInOutcome, "continue">, string> = {
  rate_limited: "Too many demos started from this network in the last few minutes. Wait a little, then try again.",
  failed: "Couldn't start a demo session. Try again.",
};
