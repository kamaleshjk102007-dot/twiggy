import Link from "next/link";
import { Clock, IndianRupee, MapPin, Star } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { FoodImage } from "@/components/common/food-image";
import { getRestaurantImage } from "@/lib/food-images";
import { cn, formatINR } from "@/lib/utils";
import type { Restaurant } from "@/types";

export function RestaurantCard({
  restaurant,
  imageUrl,
  className,
}: {
  restaurant: Restaurant;
  imageUrl?: string;
  className?: string;
}) {
  const closed = !restaurant.isOpen;
  const resolvedImage = imageUrl ?? getRestaurantImage(restaurant, { width: 720, height: 450 });

  const body = (
    <>
      <div className="relative aspect-[16/10] overflow-hidden bg-muted">
        <FoodImage
          src={resolvedImage}
          fallbackId={restaurant.id}
          alt={restaurant.name}
          loading="lazy"
          className={cn(
            "h-full w-full object-cover transition-transform duration-500 ease-out group-hover:scale-[1.04]",
            closed && "grayscale opacity-80",
          )}
        />
        {!closed && (
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-0 top-0 h-16 bg-gradient-to-b from-black/35 to-transparent"
          />
        )}
        {closed && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/50 backdrop-blur-[1px]">
            <span className="rounded-full bg-surface px-3 py-1 text-xs font-semibold text-foreground shadow-soft">
              Closed now
            </span>
          </div>
        )}
        {!closed && restaurant.tags.slice(0, 2).length > 0 && (
          <div className="absolute left-3 top-3 flex flex-wrap gap-1.5">
            {restaurant.tags.slice(0, 2).map((tag) => (
              <Badge key={tag} className="bg-surface/95 text-foreground shadow-soft backdrop-blur-md">
                {tag}
              </Badge>
            ))}
          </div>
        )}
      </div>

      <div className="space-y-1.5 p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="truncate text-[15px] font-semibold leading-snug tracking-[-0.01em] text-foreground">
            {restaurant.name}
          </h3>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-success px-1.5 py-0.5 text-xs font-semibold tabular-nums text-white shadow-soft">
            <Star className="h-3 w-3 fill-current" aria-hidden />
            {restaurant.rating.toFixed(1)}
          </span>
        </div>
        <p className="truncate text-sm text-muted-foreground">{restaurant.cuisines.join(" · ")}</p>
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <MapPin className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="truncate">{restaurant.area}</span>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-3 text-xs text-foreground-secondary">
          <span className="inline-flex items-center gap-1 tabular-nums">
            <Clock className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
            {restaurant.deliveryEtaMinutes} min
          </span>
          <span className="inline-flex items-center gap-1 tabular-nums">
            <IndianRupee className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
            {restaurant.deliveryFee === 0 ? "Free delivery" : `${formatINR(restaurant.deliveryFee)} delivery`}
          </span>
          <span className="inline-flex items-center gap-1 tabular-nums text-muted-foreground">
            {formatINR(restaurant.priceForTwo)} for two
          </span>
        </div>
      </div>
    </>
  );

  if (closed) {
    return (
      <div
        aria-label={`${restaurant.name}, closed now`}
        className={cn("group overflow-hidden rounded-2xl border border-border bg-surface shadow-card", className)}
      >
        {body}
      </div>
    );
  }

  return (
    <Link
      href={`/restaurants/${restaurant.id}`}
      className={cn(
        "group block overflow-hidden rounded-2xl border border-border bg-surface shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-border-strong hover:shadow-lift",
        className,
      )}
    >
      {body}
    </Link>
  );
}
