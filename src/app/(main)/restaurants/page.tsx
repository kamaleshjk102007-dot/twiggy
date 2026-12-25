"use client";

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { RestaurantFilters } from "@/components/restaurant/restaurant-filters";
import { RestaurantGrid } from "@/components/restaurant/restaurant-grid";
import { useRestaurants } from "@/features/restaurants/hooks";
import type { RestaurantFilters as Filters } from "@/types";

function RestaurantsView() {
  const searchParams = useSearchParams();
  const [filters, setFilters] = React.useState<Filters>(() => {
    const f: Filters = {};
    const q = searchParams.get("q");
    const sort = searchParams.get("sort");
    const cuisine = searchParams.get("cuisine");
    const maxPrice = searchParams.get("maxPrice");
    if (q) f.q = q;
    if (sort === "rating" || sort === "eta" || sort === "price" || sort === "popular") f.sort = sort;
    if (cuisine) f.cuisine = cuisine;
    if (maxPrice) f.maxPrice = Number(maxPrice);
    return f;
  });

  // Debounce text search so typing does not fire a request per key press
  const [debounced, setDebounced] = React.useState(filters);
  React.useEffect(() => {
    const t = window.setTimeout(() => setDebounced(filters), 250);
    return () => window.clearTimeout(t);
  }, [filters]);

  const query = useRestaurants(debounced);

  return (
    <div className="mx-auto max-w-[1240px] space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground sm:text-3xl">Discover restaurants</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Open kitchens near you. Closed restaurants are shown but cannot be ordered from.
        </p>
      </div>

      <RestaurantFilters filters={filters} onChange={setFilters} total={query.data?.length} />

      <RestaurantGrid
        restaurants={query.data}
        loading={query.isLoading || (query.isFetching && !query.data)}
        error={query.isError ? (query.error instanceof Error ? query.error.message : "Could not load restaurants.") : null}
        onRetry={() => void query.refetch()}
      />
    </div>
  );
}

export default function RestaurantsPage() {
  return (
    <React.Suspense fallback={null}>
      <RestaurantsView />
    </React.Suspense>
  );
}
