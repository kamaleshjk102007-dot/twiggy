"use client";

import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Clock, MapPin, Phone, XCircle } from "lucide-react";
import { OrderStatusBadge } from "@/components/orders/order-status-badge";
import { OrderTimeline } from "@/components/orders/order-timeline";
import { OrderTrackingMap } from "@/components/orders/order-tracking-map";
import { CartSummary } from "@/components/cart/cart-summary";
import { ConfirmationDialog } from "@/components/common/confirmation-dialog";
import { ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { VegMark } from "@/components/restaurant/dietary";
import { useCancelOrder, useOrder } from "@/features/orders/hooks";
import { useRestaurant } from "@/features/restaurants/hooks";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "@/stores/toast-store";
import { formatINR, formatTime, timeAgo } from "@/lib/utils";

export default function OrderTrackingPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const order = useOrder(id);
  const restaurant = useRestaurant(!order.data?.tracking ? order.data?.restaurantId ?? "" : "");
  const city = useAuthStore((state) => state.user?.city ?? "");
  const cancel = useCancelOrder();
  const [confirmOpen, setConfirmOpen] = React.useState(false);

  async function handleCancel() {
    try {
      await cancel.mutateAsync(id);
      toast.success("Order cancelled", "Your order has been cancelled.");
      setConfirmOpen(false);
    } catch (err) {
      toast.error("Could not cancel order", err instanceof Error ? err.message : undefined);
    }
  }

  if (order.isLoading) {
    return (
      <div className="mx-auto max-w-[1120px] space-y-5" role="status" aria-label="Loading order">
        <Skeleton className="h-5 w-28" />
        <Skeleton className="h-28 w-full rounded-2xl" />
        <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
          <Skeleton className="h-[420px] w-full rounded-2xl" />
          <Skeleton className="h-[420px] w-full rounded-2xl" />
        </div>
      </div>
    );
  }

  if (order.isError || !order.data) {
    return (
      <div className="mx-auto max-w-[1120px]">
        <ErrorState
          title="Could not load this order"
          message={order.error instanceof Error ? order.error.message : undefined}
          onRetry={() => void order.refetch()}
        />
        <div className="mt-4 text-center">
          <Button asChild variant="outline">
            <Link href="/orders">
              <ArrowLeft aria-hidden /> Back to orders
            </Link>
          </Button>
        </div>
      </div>
    );
  }

  const o = order.data;
  const active = o.status !== "DELIVERED" && o.status !== "CANCELLED";
  const isDemoRoute = !o.tracking || o.tracking.simulated;

  return (
    <div className="mx-auto max-w-[1120px] space-y-5 pb-8">
      <Link
        href="/orders"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden /> All orders
      </Link>

      {/* Order header */}
      <section className="rounded-2xl border border-border bg-surface p-5 shadow-card sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Order number</p>
            <div className="mt-0.5 flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-[-0.02em] text-foreground">#{o.orderNumber}</h1>
              <OrderStatusBadge status={o.status} />
              {active && (
                <span className="inline-flex items-center gap-1.5 text-xs font-medium text-success">
                  <span className="relative flex h-2 w-2" aria-hidden>
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-success opacity-60" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-success" />
                  </span>
                  Live
                </span>
              )}
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{o.restaurantName}</p>
          </div>
          <div className="text-right">
            <p className="text-xl font-semibold tabular-nums text-foreground">{formatINR(o.totals.total)}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">Placed at {formatTime(o.placedAt)}</p>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-border pt-4 text-sm">
          {active && (
            <span className="inline-flex items-center gap-1.5 font-semibold text-foreground">
              <Clock className="h-4 w-4 text-primary" aria-hidden />
              Arriving in about {o.etaMinutes} min
            </span>
          )}
          {o.status === "DELIVERED" && <span className="font-semibold text-success">Delivered</span>}
          {o.status === "CANCELLED" && <span className="font-semibold text-danger">Cancelled</span>}
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <MapPin className="h-4 w-4" aria-hidden /> {o.deliveryAddress}
          </span>
        </div>
      </section>

      <div className="grid items-start gap-5 lg:grid-cols-[1fr_340px]">
        {/* Left: map + items */}
        <div className="min-w-0 space-y-5">
          <section className="overflow-hidden rounded-2xl border border-border bg-surface shadow-card">
            <div className="flex items-center justify-between gap-3 px-5 py-3.5">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-semibold text-foreground">{isDemoRoute ? "Delivery map" : "Live tracking"}</h2>
                {isDemoRoute && <Badge variant="warning">Demo route</Badge>}
              </div>
              <p className="text-xs text-muted-foreground">Updated {timeAgo(o.updatedAt)}</p>
            </div>
            <div className="px-2 pb-2 sm:px-3 sm:pb-3">
              <OrderTrackingMap
                tracking={o.tracking}
                status={o.status}
                city={city || o.deliveryAddress}
                restaurantLocation={restaurant.data?.location}
                orderKey={o.id}
                initialEtaMinutes={o.initialEtaMinutes}
                etaMinutes={o.etaMinutes}
              />
            </div>
            {isDemoRoute && (
              <p className="px-5 pb-3 text-xs text-muted-foreground">
                Street map tiles are real. Courier movement and the approximate delivery area are a demo, not live GPS.
              </p>
            )}
          </section>

          <section className="rounded-2xl border border-border bg-surface p-5 shadow-card">
            <h2 className="text-base font-semibold text-foreground">Items in this order</h2>
            <ul className="mt-3 divide-y divide-border">
              {o.items.map((item) => (
                <li key={item.dishId} className="flex items-center gap-3 py-3 text-sm">
                  <VegMark isVeg={item.isVeg} />
                  <span className="min-w-0 flex-1 text-foreground">
                    {item.name} <span className="text-muted-foreground">× {item.quantity}</span>
                  </span>
                  <span className="shrink-0 tabular-nums text-foreground">{formatINR(item.price * item.quantity)}</span>
                </li>
              ))}
            </ul>
            <div className="mt-3 border-t border-border pt-4">
              <CartSummary totals={o.totals} />
            </div>
          </section>
        </div>

        {/* Right: progress + actions */}
        <aside className="space-y-5 lg:sticky lg:top-24">
          <section className="rounded-2xl border border-border bg-surface p-5 shadow-card">
            <h2 className="text-base font-semibold text-foreground">Order progress</h2>
            <div className="mt-4">
              <OrderTimeline order={o} />
            </div>
          </section>

          <section className="rounded-2xl border border-border bg-surface p-5 shadow-card">
            <h2 className="text-base font-semibold text-foreground">Delivery details</h2>
            <dl className="mt-3 space-y-3 text-sm">
              <div className="flex items-start gap-2.5">
                <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                <div>
                  <dt className="text-xs text-muted-foreground">Address</dt>
                  <dd className="mt-0.5 leading-snug text-foreground">{o.deliveryAddress}</dd>
                </div>
              </div>
              <div className="flex items-start gap-2.5">
                <Phone className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                <div>
                  <dt className="text-xs text-muted-foreground">Delivery partner</dt>
                  <dd className="mt-0.5 leading-snug text-foreground">
                    {o.status === "PLACED" || o.status === "CANCELLED"
                      ? "Not assigned yet"
                      : o.status === "DELIVERED"
                        ? "Delivered"
                        : "Assigned · contact details appear in the app when the partner is nearby"}
                  </dd>
                </div>
              </div>
            </dl>

            {o.canCancel && (
              <div className="mt-4 border-t border-border pt-4">
                <p className="text-xs leading-relaxed text-muted-foreground">
                  You can cancel until the kitchen starts preparing your order.
                </p>
                <Button variant="outline" className="mt-3 w-full text-danger hover:border-danger/40 hover:bg-danger-soft hover:text-danger" onClick={() => setConfirmOpen(true)}>
                  <XCircle aria-hidden /> Cancel order
                </Button>
              </div>
            )}
          </section>

          <Link
            href="/restaurants"
            className="flex items-center justify-center rounded-2xl border border-border bg-surface px-4 py-3 text-sm font-medium text-foreground shadow-soft transition-colors hover:bg-muted"
          >
            Order something else
          </Link>
        </aside>
      </div>

      <ConfirmationDialog
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        title="Cancel this order?"
        description={`Order #${o.orderNumber} from ${o.restaurantName} will be cancelled. This cannot be undone.`}
        confirmLabel="Cancel order"
        cancelLabel="Keep order"
        destructive
        loading={cancel.isPending}
        onConfirm={handleCancel}
      />
    </div>
  );
}
