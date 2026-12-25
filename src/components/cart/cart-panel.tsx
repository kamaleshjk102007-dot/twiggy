"use client";

import Link from "next/link";
import { ShoppingBag, UtensilsCrossed } from "lucide-react";
import { CartItemRow } from "./cart-item";
import { CartSummary } from "./cart-summary";
import { CheckoutButton } from "./checkout-button";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { useCartStore } from "@/stores/cart-store";
import { toast } from "@/stores/toast-store";

export function CartPanel({
  onNavigate,
  showHeader = true,
}: {
  onNavigate?: () => void;
  showHeader?: boolean;
}) {
  const { cart, loading, mutating, error, load, updateItem, removeItem } = useCartStore();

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
      const next = await removeItem(itemId);
      toast.message("Item removed", next.items.length ? undefined : "Your cart is now empty.");
    } catch (err) {
      toast.error("Could not remove item", err instanceof Error ? err.message : undefined);
    }
  }

  if (error && !cart) {
    return <ErrorState title="Cart unavailable" message={error} onRetry={() => void load()} className="border-solid" />;
  }

  if (loading && !cart) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading cart">
        {[0, 1].map((i) => (
          <div key={i} className="flex gap-3">
            <Skeleton className="h-16 w-16 rounded-xl" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-3 w-1/2" />
              <Skeleton className="h-8 w-24" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  const items = cart?.items ?? [];

  if (!items.length) {
    return (
      <EmptyState
        icon={<ShoppingBag />}
        title="Your cart is empty"
        description="Add dishes while you browse. Your items and totals appear here instantly."
        className="border-none bg-transparent py-10"
        action={
          <Link
            href="/restaurants"
            onClick={onNavigate}
            className="inline-flex h-10 items-center gap-2 rounded-xl border border-border bg-surface px-4 text-sm font-medium hover:bg-muted"
          >
            <UtensilsCrossed className="h-4 w-4" aria-hidden /> Browse restaurants
          </Link>
        }
      />
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {showHeader && cart?.restaurantName && (
        <div className="border-b border-border pb-3">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Ordering from</p>
          <p className="mt-0.5 truncate text-sm font-semibold text-foreground">{cart.restaurantName}</p>
        </div>
      )}
      <ul className="min-h-0 flex-1 divide-y divide-border overflow-y-auto scrollbar-thin">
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
      <div className="border-t border-border pt-4">
        {cart && <CartSummary totals={cart.totals} compact />}
        <div className="mt-4">
          <CheckoutButton disabled={mutating} onNavigate={onNavigate} />
        </div>
      </div>
    </div>
  );
}
