"use client";

import * as React from "react";
import { Clock, Plus, Star, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { FoodImage } from "@/components/common/food-image";
import { AllergenList, SafetyBadges, SpiceIndicator, VegMark } from "./dietary";
import { useAddToCart } from "@/features/cart/hooks";
import { ALLERGEN_LABELS, SPICE_LABELS } from "@/constants";
import { getDishImage } from "@/lib/food-images";
import { formatINR } from "@/lib/utils";
import type { Dish } from "@/types";

export function DishCard({
  dish,
  restaurantOpen,
  imageUrl,
  cuisines,
}: {
  dish: Dish;
  restaurantOpen: boolean;
  imageUrl?: string;
  cuisines?: string[];
}) {
  const [open, setOpen] = React.useState(false);
  const { add, isPending } = useAddToCart();
  const unavailable = !dish.isAvailable || !restaurantOpen;
  const resolvedImage =
    imageUrl ?? getDishImage({ id: dish.id, name: dish.name, category: dish.category, image: dish.image, cuisines });

  async function handleAdd(e?: React.MouseEvent) {
    e?.stopPropagation();
    const ok = await add(dish, { restaurantOpen });
    if (ok) setOpen(false);
  }

  const addButton = (
    <Button
      size="sm"
      variant={unavailable ? "outline" : "default"}
      disabled={unavailable}
      loading={isPending(dish.id)}
      onClick={handleAdd}
      className="w-full"
      aria-label={unavailable ? `${dish.name} is unavailable` : `Add ${dish.name} to cart`}
    >
      {!isPending(dish.id) && !unavailable && <Plus aria-hidden />}
      {!dish.isAvailable ? "Sold out" : !restaurantOpen ? "Closed" : "Add"}
    </Button>
  );

  return (
    <>
      <article className="group flex gap-4 rounded-2xl border border-border bg-surface p-4 shadow-soft transition-all duration-150 hover:border-border-strong hover:shadow-card">
        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-2">
            <VegMark isVeg={dish.isVeg} className="mt-1" />
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="text-left text-[15px] font-semibold leading-snug tracking-[-0.01em] text-foreground transition-colors hover:text-primary"
            >
              {dish.name}
            </button>
          </div>

          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1 font-medium tabular-nums text-foreground">
              <Star className="h-3 w-3 fill-amber-500 text-amber-500" aria-hidden />
              {dish.rating.toFixed(1)}
            </span>
            <span className="inline-flex items-center gap-1 tabular-nums">
              <Clock className="h-3 w-3" aria-hidden /> {dish.prepTimeMinutes} min
            </span>
            <SpiceIndicator level={dish.spiceLevel} />
          </div>

          <p className="mt-2 line-clamp-2 text-sm leading-relaxed text-muted-foreground">{dish.description}</p>

          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            <span className="text-[15px] font-semibold tabular-nums text-foreground">{formatINR(dish.price)}</span>
            {dish.isJainFriendly && <Badge variant="success">Jain friendly</Badge>}
            {!dish.dietaryVerified && <Badge variant="danger">Diet not verified</Badge>}
            {!dish.allergenInfoVerified && <Badge variant="danger">Allergens not verified</Badge>}
          </div>

          <button
            type="button"
            onClick={() => setOpen(true)}
            className="mt-2 text-left text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
          >
            {dish.allergens.length
              ? `Contains: ${dish.allergens.map((a) => ALLERGEN_LABELS[a]).join(", ")}`
              : dish.allergenInfoVerified
                ? "No major allergens listed"
                : "Allergen information is not verified"}
          </button>
        </div>

        <div className="flex w-24 shrink-0 flex-col gap-2 sm:w-32">
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label={`View details for ${dish.name}`}
            className="relative aspect-square w-full overflow-hidden rounded-xl bg-muted ring-1 ring-border/50"
          >
            <FoodImage
              src={resolvedImage}
              fallbackId={dish.id}
              alt={dish.name}
              loading="lazy"
              className="h-full w-full object-cover transition-transform duration-500 ease-out group-hover:scale-105"
            />
          </button>
          {addButton}
        </div>
      </article>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg p-0">
          <div className="relative h-52 w-full overflow-hidden rounded-t-2xl bg-muted">
            <FoodImage
              src={getDishImage({ id: dish.id, name: dish.name, category: dish.category, image: dish.image, cuisines }, { width: 800, height: 520 })}
              fallbackId={dish.id}
              alt={dish.name}
              loading="eager"
              className="h-full w-full object-cover"
            />
            <DialogClose
              className="absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-full bg-surface/90 text-foreground shadow-soft backdrop-blur-md transition-colors hover:bg-surface"
              aria-label="Close dish details"
            >
              <X className="h-4 w-4" />
            </DialogClose>
          </div>
          <div className="space-y-4 p-6 pt-2">
            <div>
              <div className="flex items-start gap-2">
                <VegMark isVeg={dish.isVeg} className="mt-1.5" />
                <DialogTitle>{dish.name}</DialogTitle>
              </div>
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{dish.description}</p>
            </div>

            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-xl bg-muted px-2 py-2.5">
                <p className="text-sm font-semibold tabular-nums text-foreground">{formatINR(dish.price)}</p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">Price</p>
              </div>
              <div className="rounded-xl bg-muted px-2 py-2.5">
                <p className="flex items-center justify-center gap-1 text-sm font-semibold tabular-nums text-foreground">
                  <Clock className="h-3.5 w-3.5" aria-hidden /> {dish.prepTimeMinutes} min
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">Prep time</p>
              </div>
              <div className="rounded-xl bg-muted px-2 py-2.5">
                <p className="flex items-center justify-center gap-1 text-sm font-semibold tabular-nums text-foreground">
                  <Star className="h-3.5 w-3.5 fill-amber-500 text-amber-500" aria-hidden /> {dish.rating.toFixed(1)}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">Rating</p>
              </div>
            </div>

            <div className="space-y-2 rounded-xl border border-border p-3.5">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Dietary &amp; allergen details
              </p>
              <SafetyBadges
                isVeg={dish.isVeg}
                isJainFriendly={dish.isJainFriendly}
                allergens={dish.allergens}
                dietaryVerified={dish.dietaryVerified}
                allergenInfoVerified={dish.allergenInfoVerified}
              />
              <div className="pt-1 text-sm">
                <span className="text-muted-foreground">Spice level: </span>
                <span className="font-medium text-foreground">{SPICE_LABELS[dish.spiceLevel]}</span>
              </div>
              <div className="space-y-1">
                <p className="text-xs text-muted-foreground">Allergens</p>
                <AllergenList allergens={dish.allergens} />
              </div>
              {(!dish.dietaryVerified || !dish.allergenInfoVerified) && (
                <p className="rounded-lg bg-danger-soft p-2.5 text-xs leading-relaxed text-danger-text">
                  This dish has not been fully verified by the kitchen. If you have an allergy, contact the
                  restaurant before ordering.
                </p>
              )}
            </div>

            <div className="flex gap-2">
              <Button variant="outline" className="flex-1" onClick={() => setOpen(false)}>
                Close
              </Button>
              <Button className="flex-1" disabled={unavailable} loading={isPending(dish.id)} onClick={() => handleAdd()}>
                {!isPending(dish.id) && !unavailable && <Plus aria-hidden />}
                {!dish.isAvailable ? "Sold out" : !restaurantOpen ? "Restaurant closed" : `Add to cart · ${formatINR(dish.price)}`}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
