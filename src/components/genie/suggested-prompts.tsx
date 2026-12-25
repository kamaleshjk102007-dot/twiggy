"use client";

import { GENIE_STARTERS } from "@/constants";

export function SuggestedPrompts({
  onSelect,
  disabled,
  prompts = GENIE_STARTERS,
}: {
  onSelect: (prompt: string) => void;
  disabled?: boolean;
  prompts?: string[];
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {prompts.map((p) => (
        <button
          key={p}
          type="button"
          disabled={disabled}
          onClick={() => onSelect(p)}
          className="rounded-full border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground-secondary transition-colors hover:border-primary/40 hover:bg-primary-soft hover:text-primary-text disabled:cursor-not-allowed disabled:opacity-50"
        >
          {p}
        </button>
      ))}
    </div>
  );
}
