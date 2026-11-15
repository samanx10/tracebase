import Link from "next/link";
import type { ReactNode } from "react";

type ButtonLinkProps = {
  href: string;
  children: ReactNode;
  /** `primary` is the one filled action; `quiet` is a text link with an arrow. */
  variant?: "primary" | "quiet";
  size?: "sm" | "md";
  external?: boolean;
};

const base = "group/btn inline-flex shrink-0 items-center gap-2 text-sm font-medium transition-colors duration-200 ease-out";

const variants = {
  primary:
    "rounded-md bg-accent px-4 text-on-accent shadow-[inset_0_-1px_0_rgb(0_0_0/0.25)] hover:bg-fg",
  quiet: "rounded-sm text-muted hover:text-fg",
};

const sizes = {
  primary: { sm: "h-9", md: "h-11" },
  quiet: { sm: "min-h-9", md: "min-h-11" },
};

/** Navigation styled as a button. Primary carries a small arrow that nudges on hover. */
export function ButtonLink({ href, children, variant = "primary", size = "md", external = false }: ButtonLinkProps) {
  const className = `${base} ${variants[variant]} ${sizes[variant][size]}`;
  const content = (
    <>
      {children}
      <Arrow diagonal={external} />
    </>
  );
  return external ? (
    <a href={href} className={className}>
      {content}
    </a>
  ) : (
    <Link href={href} className={className}>
      {content}
    </Link>
  );
}

function Arrow({ diagonal }: { diagonal: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 12 12"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`size-3 transition-transform duration-200 ease-out ${
        diagonal ? "group-hover/btn:translate-x-0.5 group-hover/btn:-translate-y-0.5" : "group-hover/btn:translate-x-0.5"
      }`}
    >
      {diagonal ? <path d="M3.5 8.5l5-5M4.5 3.5h4v4" /> : <path d="M2 6h8M6.5 2.5L10 6l-3.5 3.5" />}
    </svg>
  );
}
