"use client";

import { Minus, Plus, Trash2 } from "lucide-react";
import { FoodImage } from "@/components/common/food-image";
import { VegMark } from "@/components/restaurant/dietary";
import { Button } from "@/components/ui/button";
import { getDishImage } from "@/lib/food-images";
import { formatINR } from "@/lib/utils";
import type { CartItem } from "@/types";

export function CartItemRow({
  item,
  disabled,
  onQuantityChange,
  onRemove,
}: {
  item: CartItem;
  disabled?: boolean;
  onQuantityChange: (itemId: string, quantity: number) => void;
  onRemove: (itemId: string) => void;
}) {
  return (
    <li className="flex gap-3 py-3.5 animate-fade-up">
      <div className="h-16 w-16 shrink-0 overflow-hidden rounded-xl bg-muted">
        <FoodImage
          src={getDishImage({ id: item.dishId, name: item.name, image: item.image }, { width: 160, height: 160 })}
          fallbackId={item.dishId}
          alt={item.name}
          className="h-full w-full object-cover"
          loading="lazy"
        />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-start gap-2">
          <VegMark isVeg={item.isVeg} className="mt-0.5" />
          <p className="min-w-0 flex-1 text-sm font-medium leading-snug text-foreground">{item.name}</p>
        </div>
        <p className="mt-0.5 truncate text-xs text-muted-foreground">{item.restaurantName}</p>
        <div className="mt-2 flex items-center justify-between gap-2">
          <div className="inline-flex items-center rounded-lg border border-border bg-surface">
            <button
              type="button"
              aria-label={`Decrease quantity of ${item.name}`}
              disabled={disabled}
              onClick={() =>
                item.quantity <= 1 ? onRemove(item.id) : onQuantityChange(item.id, item.quantity - 1)
              }
              className="flex h-8 w-8 items-center justify-center rounded-l-lg text-foreground transition-colors hover:bg-muted disabled:opacity-50"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <span className="w-7 text-center text-sm font-semibold tabular-nums" aria-label={`Quantity ${item.quantity}`}>
              {item.quantity}
            </span>
            <button
              type="button"
              aria-label={`Increase quantity of ${item.name}`}
              disabled={disabled || item.quantity >= 10}
              onClick={() => onQuantityChange(item.id, item.quantity + 1)}
              className="flex h-8 w-8 items-center justify-center rounded-r-lg text-foreground transition-colors hover:bg-muted disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-semibold tabular-nums text-foreground">
              {formatINR(item.price * item.quantity)}
            </span>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove ${item.name}`}
              disabled={disabled}
              onClick={() => onRemove(item.id)}
              className="text-muted-foreground hover:text-danger"
            >
              <Trash2 aria-hidden />
            </Button>
          </div>
        </div>
      </div>
    </li>
  );
}
