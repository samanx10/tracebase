import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { AuthShell } from "@/components/auth/AuthShell";
import { getCurrentUser } from "@/lib/session";

import { DemoStart } from "./DemoStart";

export const metadata: Metadata = {
  title: "Demo",
  robots: { index: false },
};

/** "Run the demo": no form. An anonymous session, the sample agent, then its run form. */
export default function DemoPage() {
  return (
    <AuthShell>
      <Suspense fallback={<p className="text-sm text-muted">Loading…</p>}>
        <Demo />
      </Suspense>
    </AuthShell>
  );
}

async function Demo() {
  const user = await getCurrentUser();
  // Someone signed in with an account keeps their workspace; demo links take them home.
  if (user && !user.isDemo) redirect("/app");
  return <DemoStart signedIn={Boolean(user)} />;
}
