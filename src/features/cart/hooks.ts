"use client";

import * as React from "react";
import { useCartStore } from "@/stores/cart-store";
import { toast } from "@/stores/toast-store";
import { formatINR } from "@/lib/utils";
import type { Dish } from "@/types";

/** Adds a dish to the cart and shows clear feedback for every outcome. */
export function useAddToCart() {
  const [pendingDishId, setPendingDishId] = React.useState<string | null>(null);
  const addItem = useCartStore((s) => s.addItem);
  const mutating = useCartStore((s) => s.mutating);

  const add = React.useCallback(
    async (
      dish: Pick<Dish, "id" | "name" | "price">,
      options?: { restaurantOpen?: boolean; quantity?: number; silent?: boolean },
    ) => {
      if (options?.restaurantOpen === false) {
        toast.error("Restaurant is closed", "You can order from this restaurant when it reopens.");
        return false;
      }
      setPendingDishId(dish.id);
      try {
        await addItem(dish.id, options?.quantity ?? 1);
        if (!options?.silent) {
          toast.success("Added to cart", `${dish.name} · ${formatINR(dish.price)}`);
        }
        return true;
      } catch (err) {
        toast.error("Could not add to cart", err instanceof Error ? err.message : undefined);
        return false;
      } finally {
        setPendingDishId(null);
      }
    },
    [addItem],
  );

  return {
    add,
    pendingDishId,
    mutating,
    isPending: (dishId: string) => pendingDishId === dishId,
  };
}
