"use client";

import * as React from "react";
import { authApi } from "@/features/auth/api";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "@/stores/toast-store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DietaryPreferences } from "./dietary-preferences";
import { AllergenSelector } from "./allergen-selector";
import { formatINR } from "@/lib/utils";
import type { Allergen, DietaryPreference, User } from "@/types";

const BUDGET_PRESETS = [200, 300, 500, 800];

export function PreferencesForm({ user }: { user: User }) {
  const setUser = useAuthStore((s) => s.setUser);
  const [dietary, setDietary] = React.useState<DietaryPreference>(user.dietaryPreference);
  const [allergens, setAllergens] = React.useState<Allergen[]>(user.allergens);
  const [otherAllergen, setOtherAllergen] = React.useState(user.otherAllergen ?? "");
  const [budget, setBudget] = React.useState<string>(String(user.defaultBudget));
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const dirty =
    dietary !== user.dietaryPreference ||
    allergens.join(",") !== user.allergens.join(",") ||
    otherAllergen !== (user.otherAllergen ?? "") ||
    budget !== String(user.defaultBudget);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    const budgetNumber = Number(budget);
    if (!Number.isFinite(budgetNumber) || budgetNumber < 50 || budgetNumber > 10000) {
      setError("Enter a budget between ₹50 and ₹10,000.");
      return;
    }
    setError(null);
    setSaving(true);
    try {
      const updated = await authApi.updateProfile({
        dietaryPreference: dietary,
        allergens,
        otherAllergen: allergens.includes("other") ? otherAllergen.trim() : "",
        defaultBudget: Math.round(budgetNumber),
      });
      setUser(updated);
      toast.success("Food preferences saved", "Genie will use these for every recommendation.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save preferences.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSave} noValidate className="space-y-6">
      <DietaryPreferences value={dietary} onChange={setDietary} disabled={saving} />

      <AllergenSelector
        value={allergens}
        onChange={setAllergens}
        otherText={otherAllergen}
        onOtherTextChange={setOtherAllergen}
        disabled={saving}
      />

      <div className="space-y-2">
        <Label htmlFor="defaultBudget">Default budget per order</Label>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-40">
            <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">₹</span>
            <Input
              id="defaultBudget"
              type="number"
              min={50}
              max={10000}
              step={10}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              className="pl-7"
              disabled={saving}
            />
          </div>
          {BUDGET_PRESETS.map((b) => (
            <button
              key={b}
              type="button"
              disabled={saving}
              onClick={() => setBudget(String(b))}
              aria-pressed={budget === String(b)}
              className={
                budget === String(b)
                  ? "h-8 rounded-full border border-foreground bg-foreground px-3 text-xs font-medium text-brand-foreground"
                  : "h-8 rounded-full border border-border bg-surface px-3 text-xs font-medium text-foreground-secondary hover:bg-muted"
              }
            >
              {formatINR(b)}
            </button>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          Genie treats this as your usual spending limit when you do not mention a budget.
        </p>
      </div>

      {error && (
        <p role="alert" className="rounded-xl border border-danger/25 bg-danger-soft p-3 text-sm text-danger-text">
          {error}
        </p>
      )}

      <div className="flex items-center gap-3">
        <Button type="submit" loading={saving} disabled={!dirty}>
          Save preferences
        </Button>
        {!dirty && !saving && <span className="text-xs text-muted-foreground">No unsaved changes</span>}
      </div>
    </form>
  );
}
