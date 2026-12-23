import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { loadSampleAgent } from "@/app/app/run-actions";
import { NewProjectForm } from "@/components/app/NewProjectForm";
import { AuthShell } from "@/components/auth/AuthShell";
import { NameWorkspaceForm } from "@/components/auth/NameWorkspaceForm";
import { auth } from "@/lib/auth";
import { product } from "@/lib/product";
import { memberRole, ROLE_LABEL } from "@/lib/roles";
import { requireUser } from "@/lib/session";

import { skipOnboarding } from "./actions";

export const metadata: Metadata = {
  title: "Set up",
  robots: { index: false },
};

export default function OnboardingPage({ searchParams }: PageProps<"/onboarding">) {
  return (
    <AuthShell>
      <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
        <Onboarding searchParams={searchParams} />
      </Suspense>
    </AuthShell>
  );
}

async function Onboarding({ searchParams }: Pick<PageProps<"/onboarding">, "searchParams">) {
  const user = await requireUser("/onboarding");
  const { step, error } = await searchParams;

  // Demo users arrive with a workspace marker and can load their sample from Overview.
  if (user.isDemo) redirect("/app");

  if (step === "sample" && user.workspaceId) {
    return <SampleStep />;
  }
  if (step === "new") {
    return <NewProjectStep />;
  }
  if (user.workspaceId && step !== "name") {
    redirect("/app");
  }
  const invitations = user.workspaceId ? [] : await pendingInvitations();
  return (
    <>
      {error === "create" ? (
        <p role="alert" className="mb-6 text-sm text-danger">
          Couldn&apos;t create your {product.workspaceNoun}. Name it below to try again.
        </p>
      ) : null}
      {invitations.length > 0 ? <Invitations invitations={invitations} /> : null}
      <NameStep defaultValue={user.workspaceName ?? ""} />
    </>
  );
}

type Invitation = { id: string; organizationName: string; role: string };

/** Invitations waiting for this address, so an invited teammate joins instead of starting over. */
async function pendingInvitations(): Promise<Invitation[]> {
  try {
    const list = await auth.api.listUserInvitations({ headers: await headers() });
    const now = Date.now();
    return list
      .filter((i) => i.status === "pending" && new Date(i.expiresAt).getTime() > now)
      .map((i) => ({ id: i.id, organizationName: i.organizationName, role: i.role }));
  } catch {
    // Unverified email, or the auth store is down: onboarding still works without them.
    return [];
  }
}

function Invitations({ invitations }: { invitations: Invitation[] }) {
  return (
    <section aria-labelledby="invitations" className="mb-10 rounded-md border border-line p-4">
      <h2 id="invitations" className="text-sm font-medium text-fg">
        You&apos;ve been invited
      </h2>
      <ul className="mt-3 flex flex-col gap-2">
        {invitations.map((i) => (
          <li key={i.id} className="flex items-center justify-between gap-3 text-sm">
            <span className="min-w-0 truncate text-fg">
              {i.organizationName} <span className="text-muted">· {ROLE_LABEL[memberRole(i.role)]}</span>
            </span>
            <Link
              href={`/onboarding/invite/${encodeURIComponent(i.id)}`}
              className="inline-flex min-h-11 shrink-0 items-center rounded-sm px-2 text-accent underline-offset-4 hover:underline"
            >
              Join
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">Or start a {product.workspaceNoun} of your own below.</p>
    </section>
  );
}

function NewProjectStep() {
  return (
    <>
      <h1 className="text-xl font-semibold tracking-tight text-fg">New {product.workspaceNoun}</h1>
      <p className="mt-2 text-sm text-muted">
        A separate {product.workspaceNoun} with its own agents, members, keys and settings. You&apos;ll be its owner.
      </p>
      <div className="mt-8">
        <NewProjectForm placeholder={product.onboarding.nameStep.placeholder} />
      </div>
      <div className="mt-4 flex justify-center">
        <Link
          href="/app"
          className="inline-flex min-h-11 items-center rounded-sm px-3 text-sm text-muted underline-offset-4 hover:text-fg hover:underline"
        >
          Cancel
        </Link>
      </div>
    </>
  );
}

function StepCount({ current }: { current: 1 | 2 }) {
  return (
    <p className="text-sm text-muted">
      <span className="sr-only">Step </span>
      {current} of 2
    </p>
  );
}

function NameStep({ defaultValue }: { defaultValue: string }) {
  const { nameStep } = product.onboarding;
  return (
    <>
      <StepCount current={1} />
      <h1 className="mt-2 text-xl font-semibold tracking-tight text-fg">{nameStep.title}</h1>
      <p className="mt-2 text-sm text-muted">{nameStep.description}</p>
      <div className="mt-8">
        <NameWorkspaceForm
          label={`${capitalize(product.workspaceNoun)} name`}
          placeholder={nameStep.placeholder}
          defaultValue={defaultValue}
        />
      </div>
      <form action={skipOnboarding} className="mt-4 flex justify-center">
        <button
          type="submit"
          className="inline-flex min-h-11 items-center rounded-sm px-3 text-sm text-muted underline-offset-4 hover:text-fg hover:underline"
        >
          Skip setup
        </button>
      </form>
    </>
  );
}

function SampleStep() {
  const { sampleStep } = product.onboarding;
  return (
    <>
      <StepCount current={2} />
      <h1 className="mt-2 text-xl font-semibold tracking-tight text-fg">{sampleStep.title}</h1>
      <p className="mt-2 text-sm text-muted">{sampleStep.description}</p>
      <div className="mt-8 flex flex-col gap-3">
        <form action={loadSampleAgent}>
          <button
            type="submit"
            className="inline-flex h-11 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            {sampleStep.action}
          </button>
        </form>
        <Link
          href="/app"
          className="inline-flex min-h-11 items-center justify-center self-center rounded-sm px-3 text-sm text-muted underline-offset-4 hover:text-fg hover:underline"
        >
          Skip for now
        </Link>
      </div>
    </>
  );
}

function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}
