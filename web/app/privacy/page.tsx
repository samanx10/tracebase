import type { Metadata } from "next";

import { LegalPage } from "@/components/site/LegalPage";
import { site } from "@/lib/site";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description: `How ${site.name} collects, uses and deletes your data.`,
  alternates: { canonical: "/privacy" },
};

export default function PrivacyPage() {
  const email = site.legal.email;
  return (
    <LegalPage title="Privacy Policy">
      <p>
        This policy covers the hosted {site.name} service at {new URL(site.url).host}, including the public demo.
        Tracebase is in active development: where a feature below isn&apos;t live yet, this describes how it will
        handle data when it ships.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          <strong>Account information.</strong> If you sign in with Google: your name, email address, profile picture
          and Google account ID. If you sign in with GitHub: your account ID, username, name, email address and
          avatar. If you sign up with email: your name, email address and a password. We store the password only as a
          one-way hash (scrypt), never in readable form, and we record when you confirmed your email address.
        </li>
        <li>
          <strong>Demo sessions.</strong> &ldquo;Continue as demo&rdquo; creates a temporary account with a random ID and
          no personal information.
        </li>
        <li>
          <strong>Project data.</strong> What you create in a project: agents and their versions, prompts, run inputs
          and outputs, traces (model inputs and outputs, tool calls and results, token counts, timing and cost), eval
          cases and gate verdicts.
        </li>
        <li>
          <strong>Technical data.</strong> Your IP address and browser user agent, stored with your session and used
          to rate-limit sign-ins and prevent abuse.
        </li>
      </ul>

      <h2>What we don&apos;t collect</h2>
      <p>
        We don&apos;t sell your data, show ads, use your data to train models, run analytics or track you across other
        sites.
      </p>

      <h2>Cookies</h2>
      <p>We set two cookies, and neither is used for tracking or analytics:</p>
      <ul>
        <li>
          <strong>Session cookie</strong> (strictly necessary). Keeps you signed in. It is httpOnly, so scripts on the
          page can&apos;t read it.
        </li>
        <li>
          <strong>Last sign-in method</strong> (functional). Remembers whether you last used Google, GitHub or email
          so the sign-in page can point to it. Expires after 30 days.
        </li>
      </ul>
      <p>If we ever add non-essential cookies, we&apos;ll ask for your consent first.</p>

      <h2>Third parties</h2>
      <ul>
        <li>
          <strong>Google Cloud</strong> hosts the service (Cloud Run) and its database (Cloud SQL).
        </li>
        <li>
          <strong>The model provider you choose</strong> runs the language model when a version uses a paid model:
          Anthropic, an OpenAI-compatible endpoint, Google Gemini, or Vertex AI where the operator has set it up. When
          such an agent runs, its prompt, the run input and tool results are sent to that provider under the key you or
          your workspace added, and that provider&apos;s terms apply. Keys are stored encrypted and only their last four
          characters are shown after saving. The offline models send nothing to any provider.
        </li>
        <li>
          <strong>Google and GitHub</strong> handle sign-in when you choose them. We receive only the profile
          information listed above.
        </li>
        <li>
          <strong>Resend</strong> delivers account emails: address confirmation, password reset links and security
          notices. It receives your email address and the message, nothing else.
        </li>
      </ul>
      <p>We don&apos;t share your data with anyone else.</p>

      <h2>Data retention and deletion</h2>
      <p>
        We keep account and project data while your account is active. Sessions expire after 7 days without use.
        Demo data is stored without a scheduled nightly reset. Use sample tickets only. Rate-limit records hold only an IP address and a request count, and are used for nothing else. To
        delete your account and everything in it, email <a href={`mailto:${email}`}>{email}</a> from the address on
        your account.
      </p>

      <h2>Children&apos;s privacy</h2>
      <p>
        {site.name} is not directed at children under 13, and we don&apos;t knowingly collect personal information from
        them.
      </p>

      <h2>Changes to this policy</h2>
      <p>
        If we make material changes, we&apos;ll update the date at the top of this page. Continuing to use {site.name}{" "}
        after a change means you accept the updated policy.
      </p>

      <h2>Contact</h2>
      <p>
        Questions about this policy or your data: <a href={`mailto:${email}`}>{email}</a>.
      </p>
    </LegalPage>
  );
}
