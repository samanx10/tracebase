// No `import "server-only"` here: the Better Auth CLI loads this file outside Next
// to run migrations. Pages and actions reach it only through lib/session.ts, which is guarded.
import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { anonymous, jwt, lastLoginMethod, organization } from "better-auth/plugins";

import {
  PASSWORD_MAX_LENGTH,
  PASSWORD_MIN_LENGTH,
  RESET_PASSWORD_EXPIRES_IN,
  VERIFY_EMAIL_EXPIRES_IN,
} from "@/lib/auth-policy";
import { trackAuthEmail } from "@/lib/auth-email";
import { checkedAuthSecret } from "@/lib/auth-secret";
import { clientIpOptions } from "@/lib/client-ip";
import { db } from "@/lib/db";
import { actionEmail, sendEmail } from "@/lib/email";
import { product } from "@/lib/product";
import { workspaceRoleOf } from "@/lib/roles";
import { resolveWorkspace } from "@/lib/workspace";

const baseURL = requiredEnv("BETTER_AUTH_URL");

/** Seconds an emailed project invitation stays valid. */
const INVITATION_EXPIRES_IN = 60 * 60 * 24 * 7;

/**
 * Social providers are enabled only when their credentials exist, so local dev
 * works with email + password and "Continue as demo" before any OAuth app is registered.
 */
const socialProviders = {
  ...(process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET
    ? {
        google: {
          clientId: process.env.GOOGLE_CLIENT_ID,
          clientSecret: process.env.GOOGLE_CLIENT_SECRET,
          // openid, email, profile only: non-sensitive, so no Google verification review.
          scope: ["openid", "email", "profile"],
          disableDefaultScope: true,
          prompt: "select_account" as const,
        },
      }
    : {}),
  ...(process.env.GITHUB_CLIENT_ID && process.env.GITHUB_CLIENT_SECRET
    ? {
        github: {
          clientId: process.env.GITHUB_CLIENT_ID,
          clientSecret: process.env.GITHUB_CLIENT_SECRET,
          scope: ["read:user", "user:email"],
          disableDefaultScope: true,
        },
      }
    : {}),
};

export type SocialProvider = keyof typeof socialProviders;
export const enabledProviders = Object.keys(socialProviders) as SocialProvider[];

/**
 * The organization plugin's HTTP endpoints, all refused from the browser
 * (disabledPaths only applies to HTTP; auth.api calls from server actions are
 * unaffected). Exposed, they would let a member skip the checks in
 * app/app/members-actions.ts and lib/project-ops.ts, for example creating
 * projects outside onboarding or changing roles without the plain-language rules.
 */
const ORGANIZATION_PATHS = [
  "create", "check-slug", "update", "delete", "get-organization", "get-full-organization", "set-active", "list",
  "invite-member", "accept-invitation", "reject-invitation", "cancel-invitation", "get-invitation",
  "list-invitations", "list-user-invitations", "remove-member", "update-member-role", "get-active-member",
  "leave", "list-members", "get-active-member-role", "create-team", "remove-team", "update-team",
  "list-teams", "set-active-team", "list-user-teams", "list-team-members", "add-team-member",
  "remove-team-member", "has-permission", "create-role", "delete-role", "list-roles", "get-role", "update-role",
].map((p) => `/organization/${p}`);

export const auth = betterAuth({
  appName: product.name,
  baseURL,
  // Placeholders from compose, CI and the image build are refused on a public origin.
  secret: checkedAuthSecret(process.env.BETTER_AUTH_SECRET, baseURL),
  // GET /token would hand the API's bearer token to any script on the page.
  // Server code mints it through auth.api.getToken (lib/api.ts), which this
  // does not affect. The organization endpoints are server-only too (above).
  disabledPaths: ["/token", ...ORGANIZATION_PATHS],
  database: db,
  socialProviders,

  emailAndPassword: {
    enabled: true,
    // No session until the email is confirmed. This also turns on Better Auth's
    // enumeration protection: signing up with a taken email returns the same
    // response as a new one, and the real owner gets a notice instead.
    requireEmailVerification: true,
    minPasswordLength: PASSWORD_MIN_LENGTH,
    maxPasswordLength: PASSWORD_MAX_LENGTH,
    resetPasswordTokenExpiresIn: RESET_PASSWORD_EXPIRES_IN,
    // A reset means the old password may be known to someone else: end every session.
    revokeSessionsOnPasswordReset: true,
    sendResetPassword: async ({ user, url }) => {
      await sendEmail(
        actionEmail(user.email, {
          appName: product.name,
          subject: `Reset your ${product.name} password`,
          intro: `Someone asked to reset the password for your ${product.name} account. The link works once and expires in 30 minutes.`,
          action: "Choose a new password",
          url,
          outro: "If you didn't ask for this, ignore this email. Your password stays the same.",
        }),
      );
    },
    onPasswordReset: async ({ user }) => {
      await sendEmail(
        actionEmail(user.email, {
          appName: product.name,
          subject: `Your ${product.name} password was changed`,
          intro: `The password for your ${product.name} account was just changed, and every signed-in device was signed out.`,
          action: "Sign in",
          url: `${baseURL}/login`,
          outro: `If this wasn't you, reset your password now from the sign-in page and reply to this email.`,
        }),
      );
    },
    onExistingUserSignUp: async ({ user }) => {
      await trackAuthEmail(
        sendEmail(
          actionEmail(user.email, {
            appName: product.name,
            subject: `Sign-up attempt for your ${product.name} account`,
            intro: `Someone tried to create a ${product.name} account with this email, which already has one. Nothing changed.`,
            action: "Sign in",
            url: `${baseURL}/login`,
            outro: "If it was you, sign in instead. If you've forgotten your password, reset it from the sign-in page.",
          }),
        ),
      );
    },
  },

  emailVerification: {
    sendOnSignUp: true,
    // An unverified user who signs in (with the right password) gets a fresh link.
    sendOnSignIn: true,
    autoSignInAfterVerification: true,
    expiresIn: VERIFY_EMAIL_EXPIRES_IN,
    sendVerificationEmail: async ({ user, url }) => {
      await trackAuthEmail(
        sendEmail(
          actionEmail(user.email, {
            appName: product.name,
            subject: `Confirm your email for ${product.name}`,
            intro: `Confirm this address to finish creating your ${product.name} account. The link expires in 24 hours.`,
            action: "Confirm email",
            url,
            outro: "If you didn't create an account, ignore this email and nothing will happen.",
          }),
        ),
      );
    },
  },

  user: {
    additionalFields: {
      // Server-owned (`input: false`): a client can never set its own role or
      // workspace, because both end up as trusted JWT claims for the API.
      role: { type: "string", required: false, defaultValue: "user", input: false },
      // The project (organization) the user used last, where a new session starts.
      // Membership decides access (lib/workspace.ts); this is only a preference.
      // Before organizations it was the workspace itself: see scripts/migrate-workspaces.ts.
      workspaceId: { type: "string", required: false, input: false },
      // Pre-organization workspace name, read once when the workspace is adopted.
      workspaceName: { type: "string", required: false, input: false },
    },
  },

  account: {
    // ADR-001: link accounts on a verified email from a trusted provider. Better Auth
    // also requires the local user's email to be verified first (requireLocalEmailVerified,
    // on by default), so an unconfirmed password sign-up can't capture a Google/GitHub login.
    accountLinking: { enabled: true, trustedProviders: ["google", "github"] },
  },

  session: {
    expiresIn: 60 * 60 * 24 * 7,
    updateAge: 60 * 60 * 24,
    // No cookie cache: it would keep a revoked session valid for its maxAge.
    // One indexed session lookup per request is cheap at this scale.
  },

  databaseHooks: {
    user: {
      create: {
        // Demo users get a workspace marker; the API isolates their data by subject.
        before: async (user) => {
          if ((user as { isAnonymous?: boolean }).isAnonymous) {
            return {
              data: {
                ...user,
                name: "Demo user",
                role: "demo",
                workspaceId: product.demoWorkspace,
                workspaceName: "Demo",
              },
            };
          }
          return { data: user };
        },
      },
    },
  },

  rateLimit: {
    // On in production by default; DB storage so limits hold across Cloud Run instances.
    storage: "database",
    window: 60,
    max: 100,
    customRules: {
      // The public demo spends real money: throttle demo sign-ins per IP.
      "/sign-in/anonymous": { window: 60 * 10, max: 3 },
      "/sign-in/social": { window: 60, max: 10 },
      // Password guessing and email-sending endpoints get tight per-IP limits.
      "/sign-in/email": { window: 60, max: 5 },
      "/sign-up/email": { window: 60 * 10, max: 5 },
      "/request-password-reset": { window: 60 * 10, max: 3 },
      "/send-verification-email": { window: 60 * 10, max: 3 },
      "/reset-password": { window: 60 * 10, max: 10 },
    },
  },

  onAPIError: { errorURL: "/auth/error" },

  advanced: {
    cookiePrefix: product.name.toLowerCase(),
    // Secure cookies whenever we're served over https (prod), even if NODE_ENV says otherwise.
    useSecureCookies: baseURL.startsWith("https://"),
    // Per-IP limits trust only the header the deploy names (lib/client-ip.ts).
    ipAddress: clientIpOptions(process.env, baseURL),
  },

  plugins: [
    anonymous({ emailDomainName: "demo.invalid" }),
    lastLoginMethod(),
    // Projects are organizations: owner, admin and member (A1/A2). Roles map onto the
    // API's (lib/roles.ts); permissions beyond membership are enforced by the API.
    organization({
      creatorRole: "owner",
      // Demo identities live in their sandbox and never own or join a project.
      allowUserToCreateOrganization: async (user) => !(user as { isAnonymous?: boolean | null }).isAnonymous,
      membershipLimit: 100,
      invitationLimit: 100,
      invitationExpiresIn: INVITATION_EXPIRES_IN,
      cancelPendingInvitationsOnReInvite: true,
      // An invitation is accepted by the person who owns the invited address.
      requireEmailVerificationOnInvitation: true,
      sendInvitationEmail: async ({ id, email, organization: org, inviter, role }) => {
        const who = inviter.user.name || inviter.user.email;
        await sendEmail(
          actionEmail(email, {
            appName: product.name,
            subject: `${who} invited you to ${org.name} on ${product.name}`,
            intro: `${who} (${inviter.user.email}) invited you to join the ${product.workspaceNoun} ${org.name} on ${product.name} as ${role === "admin" ? "an admin" : "a member"}. The invitation expires in 7 days.`,
            action: "Accept the invitation",
            url: `${baseURL}/onboarding/invite/${encodeURIComponent(id)}`,
            outro: `If you don't know ${who}, ignore this email. Nobody joins anything unless you accept.`,
          }),
        );
      },
    }),
    jwt({
      jwt: {
        issuer: baseURL,
        audience: product.apiAudience,
        expirationTime: "15m",
        // Only what the API needs. `sub` (user id) is added by the plugin. The project
        // claim is the active organization the user is a member of, and `role` their
        // role there (lib/roles.ts); the API gates admin actions on it.
        definePayload: async ({ user, session }) => {
          const isAnonymous = (user as { isAnonymous?: boolean | null }).isAnonymous;
          if (isAnonymous || user.role === "demo") {
            return { role: "demo", [product.workspaceClaim]: product.demoWorkspace };
          }
          const workspace = await resolveWorkspace(
            user.id,
            session.activeOrganizationId as string | null | undefined,
            user.workspaceId as string | null | undefined,
          );
          return {
            role: workspaceRoleOf({ role: user.role as string | undefined, membershipRole: workspace?.role }),
            [product.workspaceClaim]: workspace?.id ?? null,
          };
        },
      },
      // Tokens are minted server-side on demand (lib/api.ts); don't sign one on every get-session.
      disableSettingJwtHeader: true,
    }),
    nextCookies(), // must stay last
  ],
});

export type Session = typeof auth.$Infer.Session;

function requiredEnv(name: string): string {
  const value = process.env[name];
  if (!value) {
    throw new Error(`Missing required environment variable ${name}. See .env.example.`);
  }
  return value;
}
