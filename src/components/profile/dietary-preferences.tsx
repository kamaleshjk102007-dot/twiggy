"use client";

import { Check } from "lucide-react";
import { DIETARY_OPTIONS } from "@/constants";
import { cn } from "@/lib/utils";
import type { DietaryPreference } from "@/types";

export function DietaryPreferences({
  value,
  onChange,
  disabled,
}: {
  value: DietaryPreference;
  onChange: (value: DietaryPreference) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset disabled={disabled} className="space-y-2">
      <legend className="text-sm font-medium text-foreground">Dietary preference</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {DIETARY_OPTIONS.map((opt) => {
          const selected = value === opt.value;
          return (
            <label
              key={opt.value}
              className={cn(
                "flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 transition-colors",
                selected ? "border-primary bg-primary-soft" : "border-border bg-surface hover:bg-muted",
                disabled && "cursor-not-allowed opacity-60",
              )}
            >
              <input
                type="radio"
                name="dietaryPreference"
                value={opt.value}
                checked={selected}
                onChange={() => onChange(opt.value)}
                className="sr-only"
              />
              <span
                aria-hidden
                className={cn(
                  "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border-2",
                  selected ? "border-primary bg-primary text-white" : "border-border-strong bg-surface",
                )}
              >
                {selected && <Check className="h-2.5 w-2.5" strokeWidth={3} />}
              </span>
              <span>
                <span className="block text-sm font-medium text-foreground">{opt.label}</span>
                <span className="block text-xs text-muted-foreground">{opt.description}</span>
              </span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
