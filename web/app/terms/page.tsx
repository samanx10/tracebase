import type { Metadata } from "next";

import { LegalPage } from "@/components/site/LegalPage";
import { site } from "@/lib/site";

export const metadata: Metadata = {
  title: "Terms and Conditions",
  description: `The terms for using ${site.name}.`,
  alternates: { canonical: "/terms" },
};

export default function TermsPage() {
  const email = site.legal.email;
  return (
    <LegalPage title="Terms and Conditions">
      <p>
        These terms govern your use of the hosted {site.name} service at {new URL(site.url).host}. By signing in,
        including with &ldquo;Continue as demo&rdquo;, you agree to them.
      </p>

      <h2>The service</h2>
      <p>
        {site.name} runs AI agents, traces each step with its cost, and runs regression evals that can block a new
        agent version. It is a free project in active development, provided &ldquo;as is&rdquo; without uptime
        guarantees. Features, limits and availability may change.
      </p>
      <p>
        The public demo is capped: a limited number of runs per demo session and a daily spending limit across all
        paid model callers. Demo data has no scheduled nightly reset. Use sample tickets only.
      </p>

      <h2>Your account</h2>
      <p>
        You can sign in with Google, GitHub, or email and password. You&apos;re responsible for keeping your account secure. If you think
        your account has been compromised, tell us right away.
      </p>

      <h2>Acceptable use</h2>
      <p>You agree not to:</p>
      <ul>
        <li>Use {site.name} for anything illegal, or to generate or store illegal content.</li>
        <li>Build agents that send spam, malware or phishing, or that act on systems you aren&apos;t authorized to use.</li>
        <li>Get around rate limits, demo caps or spending limits, for example by creating demo sessions in bulk.</li>
        <li>Try to access other users&apos; data, or probe the service&apos;s security without our permission.</li>
      </ul>
      <p>
        If you find a security issue, please report it to <a href={`mailto:${email}`}>{email}</a> instead. We may
        suspend or end access that breaks these rules, with notice where practical.
      </p>

      <h2>Your content</h2>
      <p>
        You keep all rights to the agents, prompts, inputs and data you put into {site.name}. We use them only to run
        the service for you.
      </p>
      <p>
        Agent outputs come from a language model and can be wrong. Eval results and gate verdicts help you catch
        regressions; they don&apos;t guarantee an agent is correct or safe. Check outputs before you rely on them.
      </p>

      <h2>Service availability</h2>
      <p>
        We don&apos;t guarantee that {site.name} will be uninterrupted or error-free. To the fullest extent permitted by
        law, we aren&apos;t liable for downtime, data loss, or changes to the service.
      </p>

      <h2>Termination</h2>
      <p>
        You can stop using {site.name} at any time and ask us to delete your account at{" "}
        <a href={`mailto:${email}`}>{email}</a>. We may suspend accounts that break these terms or put the service or
        other users at risk.
      </p>

      <h2>Changes to these terms</h2>
      <p>
        If we make material changes, we&apos;ll update the date at the top of this page. Continuing to use {site.name}{" "}
        after a change means you accept the updated terms.
      </p>

      <h2>Contact</h2>
      <p>
        Questions about these terms: <a href={`mailto:${email}`}>{email}</a>.
      </p>
    </LegalPage>
  );
}
