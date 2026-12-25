"use client";

import * as React from "react";
import { Clock, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { FoodImage } from "@/components/common/food-image";
import { SpiceIndicator, VegMark } from "@/components/restaurant/dietary";
import { useAddToCart } from "@/features/cart/hooks";
import { ALLERGEN_LABELS } from "@/constants";
import { getDishImage } from "@/lib/food-images";
import { formatINR } from "@/lib/utils";
import type { Recommendation } from "@/types";

export function RecommendationCard({
  recommendation,
  onAdded,
}: {
  recommendation: Recommendation;
  onAdded?: () => void;
}) {
  const { add, isPending } = useAddToCart();
  const [added, setAdded] = React.useState(false);
  const r = recommendation;

  async function handleAdd() {
    const ok = await add({ id: r.dishId, name: r.name, price: r.price });
    if (ok) {
      setAdded(true);
      onAdded?.();
    }
  }

  return (
    <article className="flex w-full gap-3 rounded-2xl border border-border bg-surface p-3 shadow-soft">
      <div className="h-20 w-20 shrink-0 overflow-hidden rounded-xl bg-muted sm:h-24 sm:w-24">
        <FoodImage
          src={getDishImage({ id: r.dishId, name: r.name, image: r.image }, { width: 240, height: 240 })}
          fallbackId={r.dishId}
          alt={r.name}
          loading="lazy"
          className="h-full w-full object-cover"
        />
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-start gap-1.5">
          <VegMark isVeg={r.isVeg} className="mt-1" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold leading-snug text-foreground">{r.name}</p>
            <p className="truncate text-xs text-muted-foreground">{r.restaurantName}</p>
          </div>
        </div>

        <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
          <span className="font-semibold tabular-nums text-foreground">{formatINR(r.price)}</span>
          <SpiceIndicator level={r.spiceLevel} />
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" aria-hidden /> {r.deliveryEtaMinutes} min
          </span>
        </div>

        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          {r.isJainFriendly && <Badge variant="success">Jain friendly</Badge>}
          {r.dietaryVerified ? (
            <Badge variant="success">Diet verified</Badge>
          ) : (
            <Badge variant="danger">Diet not verified</Badge>
          )}
          {r.allergenInfoVerified ? (
            r.allergens.length > 0 ? (
              r.allergens.map((a) => (
                <Badge key={a} variant="warning">
                  Contains {ALLERGEN_LABELS[a]}
                </Badge>
              ))
            ) : (
              <Badge variant="success">No listed allergens</Badge>
            )
          ) : (
            <Badge variant="danger">Allergens not verified</Badge>
          )}
        </div>

        <div className="mt-2.5">
          <Button size="sm" variant={added ? "success" : "default"} onClick={handleAdd} loading={isPending(r.dishId)}>
            {!isPending(r.dishId) && <Plus aria-hidden />}
            {added ? "Added · Add one more" : "Add to cart"}
          </Button>
        </div>
      </div>
    </article>
  );
}
