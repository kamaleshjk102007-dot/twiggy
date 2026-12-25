import { BadgeCheck, Clock, MapPin, Star } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { FoodImage } from "@/components/common/food-image";
import { getRestaurantImage } from "@/lib/food-images";
import { formatINR } from "@/lib/utils";
import type { RestaurantDetail } from "@/types";

export function RestaurantHeader({ restaurant }: { restaurant: RestaurantDetail }) {
  const bannerSrc = getRestaurantImage(restaurant, { width: 1280, height: 480 });

  return (
    <div className="overflow-hidden rounded-3xl border border-border bg-surface shadow-card">
      <div className="relative h-48 w-full bg-muted sm:h-64">
        <FoodImage
          src={bannerSrc}
          fallbackId={restaurant.id}
          alt={restaurant.name}
          loading="eager"
          className="h-full w-full object-cover"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/45 via-transparent to-black/10"
        />
        {!restaurant.isOpen && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/50 backdrop-blur-[1px]">
            <span className="rounded-full bg-surface px-4 py-1.5 text-sm font-semibold text-foreground shadow-lift">
              Closed now · ordering disabled
            </span>
          </div>
        )}
      </div>
      <div className="p-5 sm:p-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-display text-2xl font-semibold tracking-[-0.02em] text-foreground sm:text-3xl">
                {restaurant.name}
              </h1>
              {restaurant.isOpen ? (
                <Badge variant="success">
                  <BadgeCheck className="h-3 w-3" aria-hidden /> Open
                </Badge>
              ) : (
                <Badge variant="danger">Closed</Badge>
              )}
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              {restaurant.cuisines.join(" · ")} · {restaurant.area}
            </p>
            <p className="mt-2 max-w-xl text-sm leading-relaxed text-foreground-secondary">{restaurant.description}</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {restaurant.vegOnly && <Badge variant="success">Pure veg</Badge>}
              {restaurant.jainFriendly && <Badge variant="success">Jain friendly</Badge>}
              {restaurant.tags.map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
          </div>

          <div className="grid shrink-0 grid-cols-3 gap-px overflow-hidden rounded-2xl border border-border bg-border sm:w-[300px]">
            <div className="bg-surface px-3 py-3 text-center">
              <div className="flex items-center justify-center gap-1 text-sm font-semibold tabular-nums text-foreground">
                <Star className="h-3.5 w-3.5 fill-success text-success" aria-hidden />
                {restaurant.rating.toFixed(1)}
              </div>
              {restaurant.ratingCount > 0 && (
                <p className="mt-1 text-[11px] tabular-nums text-muted-foreground">{restaurant.ratingCount}+ ratings</p>
              )}
            </div>
            <div className="bg-surface px-3 py-3 text-center">
              <div className="flex items-center justify-center gap-1 text-sm font-semibold tabular-nums text-foreground">
                <Clock className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
                {restaurant.deliveryEtaMinutes} min
              </div>
              <p className="mt-1 text-[11px] text-muted-foreground">Delivery ETA</p>
            </div>
            <div className="bg-surface px-3 py-3 text-center">
              <div className="text-sm font-semibold tabular-nums text-foreground">
                {restaurant.deliveryFee === 0 ? "Free" : formatINR(restaurant.deliveryFee)}
              </div>
              <p className="mt-1 text-[11px] text-muted-foreground">Delivery fee</p>
            </div>
          </div>
        </div>
        <p className="mt-4 flex items-center gap-1.5 text-xs text-muted-foreground">
          <MapPin className="h-3.5 w-3.5" aria-hidden /> {restaurant.address}
        </p>
      </div>
    </div>
  );
}
