import assert from "node:assert/strict";
import { test } from "node:test";

import { contactLinks, sourceLinks } from "./site-links.ts";

test("no repository means no source links", () => {
  assert.equal(sourceLinks({}), null);
  assert.equal(sourceLinks({ SITE_GITHUB_URL: "  " }), null);
  assert.equal(sourceLinks({ SITE_GITHUB_URL: "http://github.com/x/y" }), null);
  assert.equal(sourceLinks({ SITE_GITHUB_URL: "javascript:alert(1)" }), null);
});

test("a repository gives its docs and ADR links", () => {
  assert.deepEqual(sourceLinks({ SITE_GITHUB_URL: "https://github.com/acme/tracebase/" }), {
    github: "https://github.com/acme/tracebase",
    docs: "https://github.com/acme/tracebase#readme",
    readme: "https://github.com/acme/tracebase#readme",
    adrs: "https://github.com/acme/tracebase/tree/main/docs/adr",
  });
});

test("contact is an email or an https URL", () => {
  assert.deepEqual(contactLinks({ SITE_CONTACT: "hello@example.com" }), {
    href: "mailto:hello@example.com",
    email: "hello@example.com",
  });
  assert.deepEqual(contactLinks({ SITE_CONTACT: "https://example.com/contact" }), {
    href: "https://example.com/contact",
    email: null,
  });
  assert.equal(contactLinks({}), null);
  assert.equal(contactLinks({ SITE_CONTACT: "not a contact" }), null);
});
