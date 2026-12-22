/**
 * How a server action learns who is calling. Unlike a page, an action that throws
 * replaces the whole screen with the error page, so an unreachable session store
 * (database or auth outage) becomes a form error the action can return instead.
 * Kept free of server-only imports so it can be unit tested.
 */

export const SESSION_UNAVAILABLE =
  "Tracebase can't check your session right now, so nothing was saved. Try again in a moment.";

export type ActionSession<U> =
  | { status: "ok"; user: U }
  | { status: "signed_out" }
  | { status: "unavailable"; error: string };

export async function settleSession<U>(load: () => Promise<U | null>): Promise<ActionSession<U>> {
  let user: U | null;
  try {
    user = await load();
  } catch (err) {
    console.error("session lookup failed in a server action", err);
    return { status: "unavailable", error: SESSION_UNAVAILABLE };
  }
  return user ? { status: "ok", user } : { status: "signed_out" };
}
