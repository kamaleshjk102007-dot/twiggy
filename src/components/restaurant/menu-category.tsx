"use client";

import { DishCard } from "./dish-card";
import { getDishImage } from "@/lib/food-images";
import type { MenuCategory as MenuCategoryType } from "@/types";

export function MenuCategory({
  category,
  restaurantOpen,
  cuisines,
}: {
  category: MenuCategoryType;
  restaurantOpen: boolean;
  cuisines?: string[];
}) {
  const used = new Set<string>();

  return (
    <section id={category.id} aria-labelledby={`${category.id}-heading`} className="scroll-mt-24">
      <div className="mb-3 flex items-baseline gap-2">
        <h2 id={`${category.id}-heading`} className="text-lg font-semibold tracking-[-0.01em] text-foreground">
          {category.name}
        </h2>
        <span className="text-sm tabular-nums text-muted-foreground">
          {category.dishes.length} item{category.dishes.length === 1 ? "" : "s"}
        </span>
      </div>
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        {category.dishes.map((dish) => (
          <DishCard
            key={dish.id}
            dish={dish}
            restaurantOpen={restaurantOpen}
            cuisines={cuisines}
            imageUrl={getDishImage(
              { id: dish.id, name: dish.name, category: dish.category, image: dish.image, cuisines },
              { width: 420, height: 420, used },
            )}
          />
        ))}
      </div>
    </section>
  );
}
