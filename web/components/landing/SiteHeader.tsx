import Link from "next/link";

import { ButtonLink } from "@/components/ui/ButtonLink";
import { Logo } from "@/components/ui/Logo";
import { site } from "@/lib/site";

const navLink =
  "inline-flex min-h-11 items-center rounded-sm px-3 text-sm whitespace-nowrap text-muted transition-colors duration-200 ease-out hover:text-fg";

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-line/70 bg-bg/70 backdrop-blur-xl backdrop-saturate-150">
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-2 px-4 md:px-8">
        <Link href="/" aria-label={`${site.name} home`} className="inline-flex min-h-11 items-center rounded-sm">
          <Logo />
        </Link>
        <nav aria-label="Main" className="ml-auto flex items-center sm:ml-8 sm:flex-1">
          <ul className="hidden items-center sm:flex">
            <li>
              <Link href={site.links.features} className={navLink}>
                How it works
              </Link>
            </li>
            {site.links.github ? (
              <li>
                <a href={site.links.github} className={navLink}>
                  GitHub
                </a>
              </li>
            ) : null}
          </ul>
          <Link href={site.links.signIn} className={`${navLink} sm:ml-auto`}>
            Sign in
          </Link>
        </nav>
        <ButtonLink href={site.links.demo} size="sm">
          Run the demo
        </ButtonLink>
      </div>
    </header>
  );
}
