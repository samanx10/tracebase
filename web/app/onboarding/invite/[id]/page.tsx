import type { Metadata } from "next";
import Link from "next/link";
import { headers } from "next/headers";
import { Suspense } from "react";

import { signOut } from "@/app/app/actions";
import { AuthShell } from "@/components/auth/AuthShell";
import { auth } from "@/lib/auth";
import { product } from "@/lib/product";
import { orgErrorMessage } from "@/lib/project-ops";
import { ROLE_LABEL, memberRole } from "@/lib/roles";
import { requireUser } from "@/lib/session";

import { InviteChoice } from "./InviteChoice";

export const metadata: Metadata = { title: "Invitation", robots: { index: false } };

/** Where the invitation email links. Signed out, the proxy sends people to sign in first. */
export default function InvitePage({ params }: PageProps<"/onboarding/invite/[id]">) {
  return (
    <AuthShell>
      <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
        <Invite params={params} />
      </Suspense>
    </AuthShell>
  );
}

async function Invite({ params }: Pick<PageProps<"/onboarding/invite/[id]">, "params">) {
  const { id } = await params;
  const user = await requireUser(`/onboarding/invite/${encodeURIComponent(id)}`);
  if (user.isDemo) {
    return (
      <Problem
        title="Sign in to accept this invitation"
        body="You're in a demo session. Sign out, then sign in or create an account with the address the invitation was sent to."
        signOutToo
      />
    );
  }

  let invitation: Awaited<ReturnType<typeof auth.api.getInvitation>>;
  try {
    invitation = await auth.api.getInvitation({ query: { id }, headers: await headers() });
  } catch (err) {
    const message = orgErrorMessage(err, "This invitation can't be opened right now. Try again in a moment.");
    const wrongPerson = message.includes("different email");
    return (
      <Problem
        title={wrongPerson ? "This invitation is for someone else" : "This invitation doesn't work"}
        body={wrongPerson ? `${message} You're signed in as ${user.email}.` : message}
        signOutToo={wrongPerson}
      />
    );
  }

  const role = memberRole(invitation.role);
  return (
    <>
      <p className="text-sm text-muted">Invitation</p>
      <h1 className="mt-2 text-xl font-semibold tracking-tight text-fg">Join {invitation.organizationName}</h1>
      <p className="mt-2 text-sm text-muted">
        {invitation.inviterEmail} invited you to this {product.workspaceNoun} on {product.name} as{" "}
        {role === "admin" ? "an admin" : "a member"}. You&apos;ll share its agents, runs, cases and evals.
      </p>
      <dl className="mt-6 grid grid-cols-[6rem_minmax(0,1fr)] gap-y-2 text-sm">
        <dt className="text-muted">Role</dt>
        <dd className="text-fg">{ROLE_LABEL[role]}</dd>
        <dt className="text-muted">Signed in as</dt>
        <dd className="truncate text-fg">{user.email}</dd>
      </dl>
      <div className="mt-8">
        <InviteChoice id={invitation.id} />
      </div>
    </>
  );
}

function Problem({ title, body, signOutToo = false }: { title: string; body: string; signOutToo?: boolean }) {
  return (
    <>
      <h1 className="text-xl font-semibold tracking-tight text-fg">{title}</h1>
      <p className="mt-2 text-sm text-muted">{body}</p>
      <div className="mt-8 flex flex-wrap items-center gap-4">
        {signOutToo ? (
          <form action={signOut}>
            <button
              type="submit"
              className="inline-flex h-11 items-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg"
            >
              Sign out
            </button>
          </form>
        ) : null}
        <Link href="/app" className="inline-flex min-h-11 items-center text-sm text-muted hover:text-fg">
          Go to {product.name}
        </Link>
      </div>
    </>
  );
}
