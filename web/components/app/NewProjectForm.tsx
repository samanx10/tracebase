"use client";

import { useActionState } from "react";

import { createAnotherProject, type NewProjectState } from "@/app/onboarding/invite-actions";

/** Name a second (or later) project; the switcher's "New project". */
export function NewProjectForm({ placeholder }: { placeholder: string }) {
  const [state, action, pending] = useActionState<NewProjectState, FormData>(createAnotherProject, {
    error: null,
    value: "",
  });
  return (
    <form action={action} className="flex flex-col gap-3" noValidate>
      <label htmlFor="project-name" className="text-sm font-medium text-fg">
        Project name
      </label>
      <input
        id="project-name"
        name="name"
        type="text"
        required
        maxLength={60}
        autoComplete="off"
        autoFocus
        defaultValue={state.value}
        placeholder={placeholder}
        aria-invalid={state.error ? true : undefined}
        aria-describedby={state.error ? "project-name-error" : undefined}
        className="h-11 rounded-sm border border-line bg-surface px-3 text-base text-fg placeholder:text-muted focus-visible:border-accent aria-invalid:border-danger"
      />
      <p id="project-name-error" role="alert" className="min-h-5 text-sm text-danger">
        {state.error}
      </p>
      <button
        type="submit"
        disabled={pending}
        className="inline-flex h-11 items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-fg disabled:cursor-wait disabled:opacity-70"
      >
        {pending ? "Creating…" : "Create project"}
      </button>
    </form>
  );
}
