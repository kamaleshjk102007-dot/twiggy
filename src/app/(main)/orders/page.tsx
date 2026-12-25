"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReceiptText } from "lucide-react";
import { OrderCard } from "@/components/orders/order-card";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrders } from "@/features/orders/hooks";
import { useCartStore } from "@/stores/cart-store";
import { toast } from "@/stores/toast-store";
import type { Order } from "@/types";

export default function OrdersPage() {
  const router = useRouter();
  const orders = useOrders();
  const addItem = useCartStore((s) => s.addItem);
  const [reorderingId, setReorderingId] = React.useState<string | null>(null);

  async function handleReorder(order: Order) {
    if (reorderingId) return;
    setReorderingId(order.id);
    try {
      for (const item of order.items) {
        await addItem(item.dishId, item.quantity);
      }
      toast.success("Items added to cart", `From ${order.restaurantName}`);
      router.push("/cart");
    } catch (err) {
      toast.error("Could not reorder", err instanceof Error ? err.message : undefined);
    } finally {
      setReorderingId(null);
    }
  }

  return (
    <div className="mx-auto max-w-[900px] space-y-5 pb-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground sm:text-3xl">Your orders</h1>
        <p className="mt-1 text-sm text-muted-foreground">Track active orders and reorder your favourites.</p>
      </div>

      {orders.isLoading && (
        <div className="space-y-4" role="status" aria-label="Loading orders">
          {[0, 1, 2].map((i) => (
            <div key={i} className="space-y-3 rounded-2xl border border-border bg-surface p-5">
              <Skeleton className="h-5 w-1/2" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-9 w-40" />
            </div>
          ))}
        </div>
      )}

      {orders.isError && (
        <ErrorState
          title="Could not load your orders"
          message={orders.error instanceof Error ? orders.error.message : undefined}
          onRetry={() => void orders.refetch()}
        />
      )}

      {orders.data && orders.data.length === 0 && (
        <EmptyState
          icon={<ReceiptText />}
          title="No orders yet"
          description="When you place your first order, it will appear here with live tracking."
          action={
            <Button asChild>
              <Link href="/genie">Ask Genie for a meal</Link>
            </Button>
          }
        />
      )}

      {orders.data && orders.data.length > 0 && (
        <div className="space-y-4">
          {orders.data.map((order) => (
            <OrderCard
              key={order.id}
              order={order}
              onReorder={handleReorder}
              reordering={reorderingId === order.id}
            />
          ))}
        </div>
      )}
    </div>
  );
}
