"use client";

import { Check } from "lucide-react";
import { ALLERGEN_OPTIONS } from "@/constants";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { Allergen } from "@/types";

export function AllergenSelector({
  value,
  onChange,
  otherText,
  onOtherTextChange,
  disabled,
}: {
  value: Allergen[];
  onChange: (value: Allergen[]) => void;
  otherText?: string;
  onOtherTextChange?: (value: string) => void;
  disabled?: boolean;
}) {
  function toggle(allergen: Allergen) {
    if (value.includes(allergen)) onChange(value.filter((a) => a !== allergen));
    else onChange([...value, allergen]);
  }

  return (
    <fieldset disabled={disabled} className="space-y-3">
      <legend className="text-sm font-medium text-foreground">Allergens to avoid</legend>
      <p className="text-xs text-muted-foreground">
        Genie will exclude dishes that contain these. Dishes without verified allergen data are also excluded.
      </p>
      <div className="flex flex-wrap gap-2">
        {ALLERGEN_OPTIONS.map((opt) => {
          const selected = value.includes(opt.value);
          return (
            <label
              key={opt.value}
              className={cn(
                "inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm font-medium transition-colors",
                selected ? "border-primary bg-primary-soft text-primary-text" : "border-border bg-surface text-foreground-secondary hover:bg-muted",
                disabled && "cursor-not-allowed opacity-60",
              )}
            >
              <input
                type="checkbox"
                className="sr-only"
                checked={selected}
                onChange={() => toggle(opt.value)}
              />
              {selected && <Check className="h-3.5 w-3.5" aria-hidden />}
              {opt.label}
            </label>
          );
        })}
      </div>
      {value.includes("other") && (
        <div className="space-y-1.5">
          <label htmlFor="otherAllergen" className="text-xs font-medium text-foreground">
            Tell us more (for example: sesame, mustard)
          </label>
          <Input
            id="otherAllergen"
            value={otherText ?? ""}
            onChange={(e) => onOtherTextChange?.(e.target.value)}
            placeholder="Other allergens"
            maxLength={120}
          />
        </div>
      )}
    </fieldset>
  );
}
