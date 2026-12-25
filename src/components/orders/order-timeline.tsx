import { Check, PackageCheck, X } from "lucide-react";
import { ORDER_FLOW, ORDER_STATUS_LABELS } from "@/constants";
import { cn, formatTime } from "@/lib/utils";
import type { Order } from "@/types";

export function OrderTimeline({ order }: { order: Order }) {
  const cancelled = order.status === "CANCELLED";
  const currentIndex = cancelled ? -1 : ORDER_FLOW.indexOf(order.status);
  const timeFor = (status: Order["status"]) => {
    const entry = [...order.timeline].reverse().find((t) => t.status === status);
    return entry ? formatTime(entry.at) : null;
  };

  return (
    <ol className="space-y-0" aria-label="Order progress">
      {ORDER_FLOW.map((status, index) => {
        const done = !cancelled && index < currentIndex;
        const current = !cancelled && index === currentIndex;
        const upcoming = cancelled || index > currentIndex;
        const isLast = index === ORDER_FLOW.length - 1;
        const time = timeFor(status);
        return (
          <li key={status} className="relative flex gap-3 pb-6 last:pb-0" aria-current={current ? "step" : undefined}>
            {!isLast && (
              <span
                aria-hidden
                className={cn(
                  "absolute left-[13px] top-7 h-[calc(100%-20px)] w-0.5 rounded-full",
                  done ? "bg-success" : "bg-border",
                )}
              />
            )}
            <span
              className={cn(
                "relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2",
                done && "border-success bg-success text-white",
                current && "border-primary bg-primary text-white",
                upcoming && "border-border bg-surface text-muted-foreground",
              )}
            >
              {done ? (
                <Check className="h-3.5 w-3.5" aria-hidden />
              ) : current && status === "OUT_FOR_DELIVERY" ? (
                <PackageCheck className="h-3.5 w-3.5" aria-hidden />
              ) : current ? (
                <span className="h-2 w-2 rounded-full bg-white animate-blinking" aria-hidden />
              ) : (
                <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden />
              )}
            </span>
            <div className="flex min-w-0 flex-1 items-baseline justify-between gap-2 pt-0.5">
              <p
                className={cn(
                  "text-sm",
                  current && "font-semibold text-foreground",
                  done && "font-medium text-foreground",
                  upcoming && "text-muted-foreground",
                )}
              >
                {ORDER_STATUS_LABELS[status]}
                {current && <span className="ml-2 text-xs font-normal text-primary">In progress</span>}
              </p>
              {time && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{time}</span>}
            </div>
          </li>
        );
      })}

      {cancelled && (
        <li className="flex gap-3">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 border-danger bg-danger text-white">
            <X className="h-3.5 w-3.5" aria-hidden />
          </span>
          <div className="flex flex-1 items-baseline justify-between pt-0.5">
            <p className="text-sm font-semibold text-danger">Cancelled</p>
            <span className="text-xs tabular-nums text-muted-foreground">{timeFor("CANCELLED")}</span>
          </div>
        </li>
      )}
    </ol>
  );
}
