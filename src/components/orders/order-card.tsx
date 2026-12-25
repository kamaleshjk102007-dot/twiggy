import Link from "next/link";
import { ArrowRight, CalendarDays, RotateCcw } from "lucide-react";
import { OrderStatusBadge } from "./order-status-badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatINR } from "@/lib/utils";
import type { Order } from "@/types";

export function OrderCard({
  order,
  onReorder,
  reordering,
}: {
  order: Order;
  onReorder?: (order: Order) => void;
  reordering?: boolean;
}) {
  const itemCount = order.items.reduce((n, i) => n + i.quantity, 0);

  return (
    <article className="rounded-2xl border border-border bg-surface p-5 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-base font-semibold tracking-[-0.01em] text-foreground">
              {order.restaurantName}
            </h3>
            <OrderStatusBadge status={order.status} />
          </div>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span>#{order.orderNumber}</span>
            <span className="inline-flex items-center gap-1">
              <CalendarDays className="h-3.5 w-3.5" aria-hidden /> {formatDate(order.placedAt)}
            </span>
            <span>
              {itemCount} item{itemCount === 1 ? "" : "s"}
            </span>
          </p>
        </div>
        <p className="text-base font-semibold tabular-nums text-foreground">{formatINR(order.totals.total)}</p>
      </div>

      <p className="mt-3 line-clamp-1 text-sm text-muted-foreground">
        {order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}
      </p>

      <div className="mt-4 flex flex-wrap gap-2 border-t border-border pt-4">
        <Button asChild size="sm">
          <Link href={`/orders/${order.id}`}>
            Track order <ArrowRight aria-hidden />
          </Link>
        </Button>
        {onReorder && order.status !== "CANCELLED" && (
          <Button size="sm" variant="outline" onClick={() => onReorder(order)} loading={reordering}>
            {!reordering && <RotateCcw aria-hidden />} Reorder
          </Button>
        )}
      </div>
    </article>
  );
}
