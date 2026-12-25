"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Check, Clock, MapPin, Pencil, ShoppingBag, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { VegMark } from "@/components/restaurant/dietary";
import { useApproveOrder, usePlaceOrder } from "@/features/orders/hooks";
import { useCartStore } from "@/stores/cart-store";
import { toast } from "@/stores/toast-store";
import { formatINR, formatTime } from "@/lib/utils";
import type { OrderConfirmation } from "@/types";

export function ConfirmationCard({
  confirmation,
  onDismiss,
  onPlaced,
}: {
  confirmation: OrderConfirmation;
  onDismiss?: () => void;
  /** Called after the backend confirms the order, so the placed state survives a reload. */
  onPlaced?: (orderId: string) => void;
}) {
  const router = useRouter();
  const placeOrder = usePlaceOrder();
  const approveOrder = useApproveOrder();
  const loadCart = useCartStore((s) => s.load);
  const [extraApproved, setExtraApproved] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const placedOrderId = confirmation.placedOrderId ?? null;

  // A new confirmation from a later Genie turn resets local approval state
  React.useEffect(() => {
    setExtraApproved(false);
    setError(null);
  }, [confirmation.id]);

  async function handleConfirm() {
    if (placeOrder.isPending || approveOrder.isPending || placedOrderId) return;
    setError(null);
    try {
      await approveOrder.mutateAsync({
        confirmationId: confirmation.id,
        approvedTotal: confirmation.totals.total,
        extraApprovedTotal: extraApproved ? confirmation.totals.total : undefined,
      });
      const order = await placeOrder.mutateAsync({
        confirmationId: confirmation.id,
      });
      onPlaced?.(order.id);
      toast.success("Order placed", `Order #${order.orderNumber} is confirmed.`);
      void loadCart();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not place the order.";
      setError(message);
      toast.error("Order not placed", message);
    }
  }

  function handleCancel() {
    if (placeOrder.isPending || approveOrder.isPending) return;
    onDismiss?.();
    toast.message("Order cancelled", "Nothing was placed. Your cart is unchanged.");
  }

  const c = confirmation;

  if (placedOrderId) {
    return (
      <div className="rounded-2xl border border-success/30 bg-success-soft p-4">
        <p className="flex items-center gap-2 text-sm font-semibold text-success-text">
          <Check className="h-4 w-4" aria-hidden /> Order confirmed by the restaurant system
        </p>
        <p className="mt-1 text-xs text-success-text/90">You can follow every step on the tracking page.</p>
        <Button size="sm" className="mt-3" onClick={() => router.push(`/orders/${placedOrderId}`)}>
          Track order
        </Button>
      </div>
    );
  }

  return (
    <section
      aria-label="Order confirmation preview"
      className="overflow-hidden rounded-2xl border border-border bg-surface shadow-card"
    >
      <div className="flex items-center gap-2 border-b border-border bg-background px-4 py-3">
        <ShoppingBag className="h-4 w-4 text-primary" aria-hidden />
        <h3 className="text-sm font-semibold text-foreground">Order confirmation</h3>
        <span className="ml-auto text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          Needs your approval
        </span>
      </div>

      <div className="space-y-3.5 p-4">
        <div>
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Restaurant</p>
          <p className="mt-0.5 text-sm font-semibold text-foreground">{c.restaurantName}</p>
        </div>

        <ul className="divide-y divide-border rounded-xl border border-border">
          {c.items.map((item) => (
            <li key={item.dishId} className="flex items-center gap-2.5 px-3 py-2 text-sm">
              <VegMark isVeg={item.isVeg} />
              <span className="min-w-0 flex-1 truncate text-foreground">
                {item.name} <span className="text-muted-foreground">× {item.quantity}</span>
              </span>
              <span className="shrink-0 tabular-nums text-foreground">{formatINR(item.price * item.quantity)}</span>
            </li>
          ))}
        </ul>

        <dl className="space-y-1.5 text-sm">
          <div className="flex justify-between text-muted-foreground">
            <dt>Item subtotal</dt>
            <dd className="tabular-nums text-foreground">{formatINR(c.totals.subtotal)}</dd>
          </div>
          <div className="flex justify-between text-muted-foreground">
            <dt>Delivery fee</dt>
            <dd className="tabular-nums text-foreground">
              {c.totals.deliveryFee === 0 ? <span className="text-success">Free</span> : formatINR(c.totals.deliveryFee)}
            </dd>
          </div>
          <div className="flex justify-between text-muted-foreground">
            <dt>Taxes</dt>
            <dd className="tabular-nums text-foreground">{formatINR(c.totals.taxes)}</dd>
          </div>
          {c.totals.discount > 0 && (
            <div className="flex justify-between text-success">
              <dt>Discount</dt>
              <dd className="tabular-nums">−{formatINR(c.totals.discount)}</dd>
            </div>
          )}
          <div className="flex justify-between border-t border-border pt-2 text-base font-semibold text-foreground">
            <dt>Final total</dt>
            <dd className="tabular-nums">{formatINR(c.totals.total)}</dd>
          </div>
        </dl>

        <div className="grid gap-2 text-xs sm:grid-cols-2">
          <div className="rounded-xl bg-background p-3">
            <p className="flex items-center gap-1.5 font-medium text-muted-foreground">
              <MapPin className="h-3.5 w-3.5" aria-hidden /> Delivery address
            </p>
            <p className="mt-1 leading-snug text-foreground">{c.deliveryAddress || "No address saved"}</p>
          </div>
          <div className="rounded-xl bg-background p-3">
            <p className="flex items-center gap-1.5 font-medium text-muted-foreground">
              <Clock className="h-3.5 w-3.5" aria-hidden /> Estimated arrival
            </p>
            <p className="mt-1 leading-snug text-foreground">Around {formatTime(c.estimatedArrival)}</p>
          </div>
        </div>

        {c.requiresExtraApproval && (
          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-warning/40 bg-warning-soft p-3 text-xs">
            <input
              type="checkbox"
              checked={extraApproved}
              onChange={(e) => setExtraApproved(e.target.checked)}
              className="mt-0.5 h-4 w-4 accent-warning"
            />
            <span className="text-warning-text">
              <strong className="font-semibold">Extra approval required.</strong> This order is above{" "}
              {formatINR(c.approvalThreshold)}. Tick to approve the total of{" "}
              <strong className="font-semibold">{formatINR(c.totals.total)}</strong>.
            </span>
          </label>
        )}

        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-danger/25 bg-danger-soft p-3 text-xs text-danger-text">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            <span>{error}</span>
          </div>
        )}

        <div className="flex flex-col gap-2">
          <Button
            onClick={handleConfirm}
            loading={placeOrder.isPending || approveOrder.isPending}
            disabled={approveOrder.isPending || placeOrder.isPending || (c.requiresExtraApproval && !extraApproved)}
            className="w-full"
          >
            {!placeOrder.isPending && <Check aria-hidden />}
            {approveOrder.isPending ? "Recording approval…" : placeOrder.isPending ? "Placing order…" : `Confirm order · ${formatINR(c.totals.total)}`}
          </Button>
          <div className="grid grid-cols-2 gap-2">
            <Button variant="outline" size="sm" onClick={() => router.push("/cart")} disabled={placeOrder.isPending || approveOrder.isPending}>
              <Pencil aria-hidden /> Edit cart
            </Button>
            <Button variant="ghost" size="sm" onClick={handleCancel} disabled={placeOrder.isPending || approveOrder.isPending}>
              <X aria-hidden /> Cancel
            </Button>
          </div>
        </div>

        <p className="text-center text-[11px] leading-relaxed text-muted-foreground">
          Genie never places an order on its own. Your approval is recorded against this bill before the
          backend creates the order.
        </p>
      </div>
    </section>
  );
}
