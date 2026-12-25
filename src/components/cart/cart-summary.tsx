import { formatINR } from "@/lib/utils";
import type { CartTotals } from "@/types";
import { Badge } from "@/components/ui/badge";

export function CartSummary({ totals, compact = false }: { totals: CartTotals; compact?: boolean }) {
  return (
    <dl className={compact ? "space-y-1.5 text-sm" : "space-y-2.5 text-sm"}>
      <div className="flex justify-between text-muted-foreground">
        <dt>Item subtotal</dt>
        <dd className="tabular-nums text-foreground">{formatINR(totals.subtotal)}</dd>
      </div>
      <div className="flex justify-between text-muted-foreground">
        <dt>Delivery fee</dt>
        <dd className="tabular-nums text-foreground">
          {totals.deliveryFee === 0 ? <span className="text-success">Free</span> : formatINR(totals.deliveryFee)}
        </dd>
      </div>
      <div className="flex justify-between text-muted-foreground">
        <dt>Taxes (5%)</dt>
        <dd className="tabular-nums text-foreground">{formatINR(totals.taxes)}</dd>
      </div>
      {totals.discount > 0 && (
        <div className="flex justify-between text-success">
          <dt className="flex items-center gap-1.5">
            Discount
            <Badge variant="success" className="text-[10px]">Applied</Badge>
          </dt>
          <dd className="tabular-nums">−{formatINR(totals.discount)}</dd>
        </div>
      )}
      <div className="flex justify-between border-t border-border pt-2.5 text-base font-semibold text-foreground">
        <dt>Total</dt>
        <dd className="tabular-nums">{formatINR(totals.total)}</dd>
      </div>
    </dl>
  );
}
