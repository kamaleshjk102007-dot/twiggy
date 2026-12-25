"use client";

import * as React from "react";
import { AlertTriangle, Check, Clock, MapPin, Pencil, ShieldCheck, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { VegMark } from "@/components/restaurant/dietary";
import { CartSummary } from "./cart-summary";
import { formatINR, formatTime } from "@/lib/utils";
import type { OrderPreview } from "@/types";

/**
 * Order confirmation card used before an order is placed. The user must
 * explicitly approve. Orders above the approval threshold need extra approval.
 */
export function OrderPreviewDialog({
  open,
  onOpenChange,
  preview,
  submitting,
  error,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  preview: OrderPreview | null;
  submitting: boolean;
  error: string | null;
  onConfirm: (extraApproved: boolean) => void;
}) {
  const [extraApproved, setExtraApproved] = React.useState(false);

  React.useEffect(() => {
    if (open) setExtraApproved(false);
  }, [open, preview?.confirmationId]);

  if (!preview) return null;

  const needsExtra = preview.requiresExtraApproval;
  const confirmDisabled = submitting || (needsExtra === true && !extraApproved);

  return (
    <Dialog open={open} onOpenChange={(v) => (!submitting ? onOpenChange(v) : undefined)}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Confirm your order</DialogTitle>
          <DialogDescription>
            Check everything below. Nothing is ordered until you press Confirm order.
          </DialogDescription>
        </DialogHeader>

        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-danger/25 bg-danger-soft p-3 text-sm text-danger-text">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            <span>{error}</span>
          </div>
        )}

        <div className="space-y-4">
          <div className="rounded-xl border border-border p-4">
            <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Restaurant</p>
            <p className="mt-0.5 text-sm font-semibold text-foreground">{preview.restaurantName ?? "—"}</p>
          </div>

          <div>
            <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Dishes</p>
            <ul className="divide-y divide-border rounded-xl border border-border">
              {preview.items.map((item) => (
                <li key={item.dishId} className="flex items-center gap-3 px-3.5 py-2.5 text-sm">
                  <VegMark isVeg={item.isVeg} />
                  <span className="min-w-0 flex-1 truncate text-foreground">
                    {item.name} <span className="text-muted-foreground">× {item.quantity}</span>
                  </span>
                  <span className="shrink-0 tabular-nums text-foreground">{formatINR(item.price * item.quantity)}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-border p-3.5">
              <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                <MapPin className="h-3.5 w-3.5" aria-hidden /> Deliver to
              </p>
              <p className="mt-1 text-sm leading-snug text-foreground">{preview.deliveryAddress || "No address saved"}</p>
            </div>
            <div className="rounded-xl border border-border p-3.5">
              <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                <Clock className="h-3.5 w-3.5" aria-hidden /> Estimated arrival
              </p>
              <p className="mt-1 text-sm leading-snug text-foreground">
                Around {formatTime(preview.estimatedArrival)}
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-border p-4">
            <CartSummary totals={preview} />
          </div>

          {needsExtra && (
            <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-warning/40 bg-warning-soft p-3.5 text-sm">
              <input
                type="checkbox"
                checked={extraApproved}
                onChange={(e) => setExtraApproved(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-warning"
              />
              <span className="text-warning-text">
                <strong className="font-semibold">Extra approval needed.</strong> This order is above{" "}
                {formatINR(preview.approvalThreshold)}. Tick this box to approve the higher amount of{" "}
                <strong className="font-semibold">{formatINR(preview.total)}</strong>.
              </span>
            </label>
          )}

          <p className="flex items-start gap-2 text-xs text-muted-foreground">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" aria-hidden />
            The backend checks your cart, confirmation ID and session again before the order is placed.
          </p>
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
          <div className="flex gap-2">
            <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={submitting}>
              <X aria-hidden /> Cancel
            </Button>
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={submitting}>
              <Pencil aria-hidden /> Edit cart
            </Button>
          </div>
          <Button onClick={() => onConfirm(extraApproved)} loading={submitting} disabled={confirmDisabled}>
            {!submitting && <Check aria-hidden />}
            {submitting ? "Placing order…" : `Confirm order · ${formatINR(preview.total)}`}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
