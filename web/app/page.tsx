import { Comparison } from "@/components/landing/Comparison";
import { FinalCta } from "@/components/landing/FinalCta";
import { GateSection } from "@/components/landing/GateSection";
import { Hero } from "@/components/landing/Hero";
import { Loop } from "@/components/landing/Loop";
import { SiteHeader } from "@/components/landing/SiteHeader";
import { SiteFooter } from "@/components/site/SiteFooter";

// Fully static: every section renders from typed data in lib/, so the whole
// page prerenders at build time under Cache Components.
export default function Home() {
  return (
    <>
      <SiteHeader />
      <main id="main" tabIndex={-1} className="focus:outline-none">
        <Hero />
        <Comparison />
        <Loop />
        <GateSection />
        <FinalCta />
      </main>
      <SiteFooter note="Traces, costs and verdicts on this page are illustrative sample data." />
    </>
  );
}
