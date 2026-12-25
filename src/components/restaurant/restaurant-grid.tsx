import { UtensilsCrossed } from "lucide-react";
import { RestaurantCard } from "./restaurant-card";
import { CardGridSkeleton, EmptyState, ErrorState } from "@/components/common/states";
import { getRestaurantImage } from "@/lib/food-images";
import type { Restaurant } from "@/types";

export function RestaurantGrid({
  restaurants,
  loading,
  error,
  onRetry,
  skeletonCount = 8,
  emptyTitle = "No restaurants found",
  emptyDescription = "Try a different cuisine, area or filter.",
}: {
  restaurants?: Restaurant[];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  skeletonCount?: number;
  emptyTitle?: string;
  emptyDescription?: string;
}) {
  if (loading) return <CardGridSkeleton count={skeletonCount} />;
  if (error) return <ErrorState message={error} onRetry={onRetry} />;
  if (!restaurants?.length) {
    return <EmptyState icon={<UtensilsCrossed />} title={emptyTitle} description={emptyDescription} />;
  }

  const used = new Set<string>();

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {restaurants.map((r) => (
        <RestaurantCard
          key={r.id}
          restaurant={r}
          imageUrl={getRestaurantImage(r, { width: 720, height: 450, used })}
        />
      ))}
    </div>
  );
}
