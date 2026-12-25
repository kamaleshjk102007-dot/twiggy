"use client";

import * as React from "react";
import { Home, MapPin, Plus, Star, Trash2 } from "lucide-react";
import { authApi } from "@/features/auth/api";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "@/stores/toast-store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ConfirmationDialog } from "@/components/common/confirmation-dialog";
import { uid } from "@/lib/utils";
import type { Address, User } from "@/types";

export function AddressManager({ user }: { user: User }) {
  const setUser = useAuthStore((s) => s.setUser);
  const [adding, setAdding] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [removeTarget, setRemoveTarget] = React.useState<Address | null>(null);
  const [form, setForm] = React.useState({ label: "Home", line1: "", city: user.city, pincode: "" });

  async function saveAddresses(addresses: Address[], successMessage: string) {
    setSaving(true);
    setError(null);
    try {
      const main = addresses.find((a) => a.isDefault) ?? addresses[0];
      const updated = await authApi.updateProfile({
        addresses,
        address: main?.line1 ?? user.address,
        city: main?.city ?? user.city,
      });
      setUser(updated);
      toast.success(successMessage);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save address.");
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    const label = form.label.trim() || "Home";
    const line1 = form.line1.trim();
    const city = form.city.trim();
    if (line1.length < 5) {
      setError("Enter a full address (at least 5 characters).");
      return;
    }
    if (city.length < 2) {
      setError("Enter your city.");
      return;
    }
    const newAddress: Address = {
      id: uid("addr"),
      label,
      line1,
      city,
      pincode: form.pincode.trim() || undefined,
      isDefault: user.addresses.length === 0,
    };
    const ok = await saveAddresses([...user.addresses, newAddress], "Address added");
    if (ok) {
      setForm({ label: "Home", line1: "", city: user.city, pincode: "" });
      setAdding(false);
    }
  }

  async function handleSetDefault(id: string) {
    const next = user.addresses.map((a) => ({ ...a, isDefault: a.id === id }));
    await saveAddresses(next, "Default address updated");
  }

  async function handleRemove() {
    if (!removeTarget) return;
    const rest = user.addresses.filter((a) => a.id !== removeTarget.id);
    if (rest.length && !rest.some((a) => a.isDefault)) rest[0] = { ...rest[0], isDefault: true };
    const ok = await saveAddresses(rest, "Address removed");
    if (ok) setRemoveTarget(null);
  }

  return (
    <div className="space-y-4">
      {user.addresses.length === 0 && !adding && (
        <div className="rounded-xl border border-dashed border-border p-5 text-center text-sm text-muted-foreground">
          No saved addresses yet. Add one so orders know where to go.
        </div>
      )}

      <ul className="space-y-2.5">
        {user.addresses.map((a) => (
          <li
            key={a.id}
            className="flex items-start gap-3 rounded-xl border border-border bg-surface p-3.5"
          >
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground">
              {a.label.toLowerCase() === "home" ? <Home className="h-4 w-4" aria-hidden /> : <MapPin className="h-4 w-4" aria-hidden />}
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-foreground">
                {a.label}
                {a.isDefault && (
                  <span className="rounded-full bg-success-soft px-2 py-0.5 text-[10px] font-medium text-success-text">
                    Default
                  </span>
                )}
              </p>
              <p className="mt-0.5 text-sm text-muted-foreground">
                {a.line1}
                {a.pincode ? `, ${a.pincode}` : ""}, {a.city}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {!a.isDefault && (
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={saving}
                  onClick={() => void handleSetDefault(a.id)}
                  aria-label={`Set ${a.label} as default address`}
                  title="Set as default"
                >
                  <Star aria-hidden />
                </Button>
              )}
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={saving}
                onClick={() => setRemoveTarget(a)}
                aria-label={`Remove ${a.label} address`}
                className="text-muted-foreground hover:text-danger"
              >
                <Trash2 aria-hidden />
              </Button>
            </div>
          </li>
        ))}
      </ul>

      {adding ? (
        <form onSubmit={handleAdd} noValidate className="space-y-4 rounded-xl border border-border p-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="addr-label">Label</Label>
              <Input
                id="addr-label"
                value={form.label}
                onChange={(e) => setForm((f) => ({ ...f, label: e.target.value }))}
                placeholder="Home, Work…"
                maxLength={24}
              />
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="addr-city">City</Label>
              <Input
                id="addr-city"
                value={form.city}
                onChange={(e) => setForm((f) => ({ ...f, city: e.target.value }))}
                placeholder="Bengaluru"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="addr-line1">Full address</Label>
            <Input
              id="addr-line1"
              value={form.line1}
              onChange={(e) => setForm((f) => ({ ...f, line1: e.target.value }))}
              placeholder="Flat, building, street"
            />
          </div>
          <div className="space-y-1.5 sm:w-48">
            <Label htmlFor="addr-pincode">Pincode (optional)</Label>
            <Input
              id="addr-pincode"
              value={form.pincode}
              onChange={(e) => setForm((f) => ({ ...f, pincode: e.target.value.replace(/\D/g, "").slice(0, 6) }))}
              inputMode="numeric"
              placeholder="560038"
            />
          </div>
          <div className="flex gap-2">
            <Button type="submit" loading={saving}>
              Save address
            </Button>
            <Button type="button" variant="ghost" onClick={() => { setAdding(false); setError(null); }} disabled={saving}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <Button variant="outline" onClick={() => setAdding(true)}>
          <Plus aria-hidden /> Add new address
        </Button>
      )}

      {error && (
        <p role="alert" className="rounded-xl border border-danger/25 bg-danger-soft p-3 text-sm text-danger-text">
          {error}
        </p>
      )}

      <ConfirmationDialog
        open={!!removeTarget}
        onOpenChange={(v) => !v && setRemoveTarget(null)}
        title="Remove this address?"
        description={removeTarget ? `${removeTarget.line1}, ${removeTarget.city} will be removed from your saved addresses.` : undefined}
        confirmLabel="Remove"
        destructive
        loading={saving}
        onConfirm={() => void handleRemove()}
      />
    </div>
  );
}
