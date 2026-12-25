"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, MapPin, ReceiptText, Sparkles, UtensilsCrossed } from "lucide-react";
import { CartItemRow } from "@/components/cart/cart-item";
import { CartSummary } from "@/components/cart/cart-summary";
import { CheckoutButton } from "@/components/cart/checkout-button";
import { OrderPreviewDialog } from "@/components/cart/order-preview-dialog";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ordersApi } from "@/features/orders/api";
import { useApproveOrder, usePlaceOrder } from "@/features/orders/hooks";
import { useCartStore } from "@/stores/cart-store";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "@/stores/toast-store";
import { formatINR } from "@/lib/utils";
import type { OrderPreview } from "@/types";

export default function CartPage() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const { cart, loading, error, mutating, load, updateItem, removeItem, reset } = useCartStore();
  const placeOrder = usePlaceOrder();
  const approveOrder = useApproveOrder();

  const [preview, setPreview] = React.useState<OrderPreview | null>(null);
  const [previewOpen, setPreviewOpen] = React.useState(false);
  const [previewLoading, setPreviewLoading] = React.useState(false);
  const [previewError, setPreviewError] = React.useState<string | null>(null);
  const [orderError, setOrderError] = React.useState<string | null>(null);

  const defaultAddress =
    user?.addresses.find((a) => a.isDefault) ?? user?.addresses[0] ?? null;
  const needsAddress = !defaultAddress;

  async function handleQuantity(itemId: string, quantity: number) {
    try {
      if (quantity <= 0) await removeItem(itemId);
      else await updateItem(itemId, quantity);
    } catch (err) {
      toast.error("Could not update cart", err instanceof Error ? err.message : undefined);
    }
  }

  async function handleRemove(itemId: string) {
    try {
      await removeItem(itemId);
      toast.message("Item removed");
    } catch (err) {
      toast.error("Could not remove item", err instanceof Error ? err.message : undefined);
    }
  }

  async function handlePreview() {
    if (!defaultAddress) {
      toast.error("Add a delivery address", "Add an address in your profile before previewing an order.");
      return;
    }
    setPreviewLoading(true);
    setPreviewError(null);
    setOrderError(null);
    try {
      const p = await ordersApi.preview();
      setPreview(p);
      setPreviewOpen(true);
    } catch (err) {
      toast.error("Could not preview order", err instanceof Error ? err.message : undefined);
    } finally {
      setPreviewLoading(false);
    }
  }

  async function handleConfirm(extraApproved: boolean) {
    if (!preview?.confirmationId || placeOrder.isPending || approveOrder.isPending) return;
    setOrderError(null);
    try {
      await approveOrder.mutateAsync({
        confirmationId: preview.confirmationId,
        approvedTotal: preview.total,
        extraApprovedTotal: extraApproved ? preview.total : undefined,
        addressId: defaultAddress?.id,
      });
      const order = await placeOrder.mutateAsync({
        confirmationId: preview.confirmationId,
        addressId: defaultAddress?.id,
      });
      reset();
      void load();
      setPreviewOpen(false);
      setPreview(null);
      toast.success("Order placed", `Order #${order.orderNumber} is confirmed.`);
      router.push(`/orders/${order.id}`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not place the order.";
      setOrderError(message);
    }
  }

  if (error && !cart) {
    return (
      <div className="mx-auto max-w-[1100px]">
        <ErrorState title="Could not load your cart" message={error} onRetry={() => void load()} />
      </div>
    );
  }

  if (loading && !cart) {
    return (
      <div className="mx-auto max-w-[1100px] space-y-4" role="status" aria-label="Loading cart">
        <Skeleton className="h-8 w-44" />
        <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
          <div className="space-y-4 rounded-2xl border border-border bg-surface p-5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex gap-3">
                <Skeleton className="h-16 w-16 rounded-xl" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-3 w-1/3" />
                  <Skeleton className="h-8 w-24" />
                </div>
              </div>
            ))}
          </div>
          <Skeleton className="h-72 w-full rounded-2xl" />
        </div>
      </div>
    );
  }

  const items = cart?.items ?? [];

  if (!items.length) {
    return (
      <div className="mx-auto max-w-[1100px] space-y-6">
        <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground sm:text-3xl">Your cart</h1>
        <EmptyState
          icon={<UtensilsCrossed />}
          title="Your cart is empty"
          description="Good food is one conversation away. Ask Genie for a recommendation, or browse restaurants near you."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button asChild>
                <Link href="/genie">
                  <Sparkles aria-hidden /> Ask Genie
                </Link>
              </Button>
              <Button asChild variant="outline">
                <Link href="/restaurants">Browse restaurants</Link>
              </Button>
            </div>
          }
        />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[1100px] space-y-5 pb-8">
      <div className="flex items-center gap-3">
        <Link
          href="/restaurants"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden /> Keep browsing
        </Link>
      </div>
      <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground sm:text-3xl">Your cart</h1>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_360px]">
        <section aria-label="Cart items" className="rounded-2xl border border-border bg-surface p-5 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div>
              <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Ordering from</p>
              <p className="mt-0.5 text-base font-semibold text-foreground">{cart?.restaurantName}</p>
            </div>
            {cart?.restaurantId && (
              <Button asChild variant="outline" size="sm">
                <Link href={`/restaurants/${cart.restaurantId}`}>Add more items</Link>
              </Button>
            )}
          </div>
          <ul className="divide-y divide-border">
            {items.map((item) => (
              <CartItemRow
                key={item.id}
                item={item}
                disabled={mutating}
                onQuantityChange={handleQuantity}
                onRemove={handleRemove}
              />
            ))}
          </ul>
        </section>

        <aside className="space-y-4 lg:sticky lg:top-24">
          <div className="rounded-2xl border border-border bg-surface p-5 shadow-card">
            <h2 className="text-base font-semibold text-foreground">Bill details</h2>
            <div className="mt-3">{cart && <CartSummary totals={cart.totals} />}</div>
            {cart && cart.totals.subtotal < 600 && (
              <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-xs text-muted-foreground">
                Add {formatINR(600 - cart.totals.subtotal)} more to unlock a 10% discount (up to ₹100).
              </p>
            )}
            <div className="mt-4 flex items-start gap-2 rounded-xl border border-border p-3 text-sm">
              <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden />
              <div className="min-w-0">
                <p className="text-xs font-medium text-muted-foreground">Deliver to</p>
                <p className="mt-0.5 truncate text-foreground">
                  {defaultAddress ? (
                    `${defaultAddress.line1}, ${defaultAddress.city}`
                  ) : (
                    <Link href="/profile" className="font-medium text-primary hover:underline">
                      Add an address in your profile
                    </Link>
                  )}
                </p>
              </div>
            </div>
            <CheckoutButton
              className="mt-4"
              label="Preview order"
              onClick={handlePreview}
              disabled={mutating || previewLoading || needsAddress}
            />
            <p className="mt-3 text-center text-xs text-muted-foreground">
              {needsAddress
                ? "Add a delivery address in your profile to preview and place your order."
                : "You review the full order before anything is placed."}
            </p>
          </div>

          <Link
            href="/genie"
            className="flex items-center gap-3 rounded-2xl border border-border bg-surface p-4 text-sm shadow-soft transition-colors hover:border-primary/40"
          >
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary">
              <Sparkles className="h-4 w-4" aria-hidden />
            </span>
            <span>
              <span className="block font-medium text-foreground">Want changes?</span>
              <span className="block text-xs text-muted-foreground">Ask Genie: &quot;make it two&quot; or &quot;something cheaper&quot;.</span>
            </span>
          </Link>
        </aside>
      </div>

      {previewLoading && (
        <p className="flex items-center justify-center gap-2 text-sm text-muted-foreground" role="status">
          <ReceiptText className="h-4 w-4 animate-pulse" aria-hidden /> Preparing your order preview…
        </p>
      )}
      {previewError && <p className="text-center text-sm text-danger">{previewError}</p>}

      <OrderPreviewDialog
        open={previewOpen}
        onOpenChange={(v) => {
          if (!placeOrder.isPending && !approveOrder.isPending) {
            setPreviewOpen(v);
            if (!v) setOrderError(null);
          }
        }}
        preview={preview}
        submitting={placeOrder.isPending || approveOrder.isPending}
        error={orderError}
        onConfirm={handleConfirm}
      />
    </div>
  );
}
