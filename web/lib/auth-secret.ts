/**
 * The startup check on BETTER_AUTH_SECRET (ported from Conduit's lib/auth.ts, kept
 * in its own file so it can be tested without loading Better Auth).
 *
 * Compose, CI, the image build and the migrate job all run with placeholder
 * secrets. That is fine on this machine; on a real host the placeholder would sign
 * sessions and seal the JWKS private key with a value anyone can read in this repo.
 */

/** Placeholders this repo ships (compose, CI, Dockerfile, deploy scripts). */
export const PLACEHOLDER_SECRETS = /not-a-secret|not-used-for-anything-real|placeholder/;

/** True for an https origin that is not this machine. */
export function isPublicOrigin(url: string): boolean {
  try {
    const { protocol, hostname } = new URL(url);
    return protocol === "https:" && !["localhost", "127.0.0.1", "[::1]", "::1"].includes(hostname);
  } catch {
    return false;
  }
}

/** The secret to hand Better Auth, or a startup error when a placeholder would serve the public. */
export function checkedAuthSecret(secret: string | undefined, baseURL: string): string {
  if (!secret) {
    throw new Error("Missing required environment variable BETTER_AUTH_SECRET. See .env.example.");
  }
  if (PLACEHOLDER_SECRETS.test(secret) && isPublicOrigin(baseURL)) {
    throw new Error(
      "BETTER_AUTH_SECRET is a placeholder. Set a real secret (openssl rand -base64 32) before serving " + baseURL,
    );
  }
  return secret;
}
