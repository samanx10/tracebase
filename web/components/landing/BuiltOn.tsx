import { stack } from "@/lib/stack";

/** The stack, as plain wordmarks with the job each piece does. No logos, no customers. */
export function BuiltOn() {
  return (
    <div className="reveal grid gap-x-8 gap-y-6 pb-16 sm:pb-20 lg:grid-cols-[8rem_minmax(0,1fr)] lg:items-baseline">
      <h2 className="text-sm text-dim">Built on</h2>
      <ul className="grid grid-cols-3 gap-x-4 gap-y-6 sm:gap-x-6 lg:grid-cols-5">
        {stack.map((item) => (
          <li key={item.name}>
            <p className="text-sm font-medium tracking-[-0.02em] text-fg/90 sm:text-base">{item.name}</p>
            <p className="mt-1 font-mono text-2xs text-dim">{item.role}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
