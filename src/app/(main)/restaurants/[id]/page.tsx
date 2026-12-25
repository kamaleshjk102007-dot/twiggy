"use client";

import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Leaf, Search, Sparkles, X } from "lucide-react";
import { RestaurantHeader } from "@/components/restaurant/restaurant-header";
import { MenuCategory } from "@/components/restaurant/menu-category";
import { CardGridSkeleton, EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useRestaurant, useRestaurantMenu } from "@/features/restaurants/hooks";
import { cn } from "@/lib/utils";

export default function RestaurantDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const restaurant = useRestaurant(id);
  const menu = useRestaurantMenu(id);

  const [search, setSearch] = React.useState("");
  const [vegOnly, setVegOnly] = React.useState(false);
  const [jainOnly, setJainOnly] = React.useState(false);
  const [activeCategory, setActiveCategory] = React.useState<string | null>(null);

  const filteredMenu = React.useMemo(() => {
    if (!menu.data) return [];
    const needle = search.trim().toLowerCase();
    return menu.data
      .map((cat) => ({
        ...cat,
        dishes: cat.dishes.filter((d) => {
          if (vegOnly && !d.isVeg) return false;
          if (jainOnly && !d.isJainFriendly) return false;
          if (needle && !`${d.name} ${d.description} ${d.category}`.toLowerCase().includes(needle)) return false;
          return true;
        }),
      }))
      .filter((cat) => cat.dishes.length > 0);
  }, [menu.data, search, vegOnly, jainOnly]);

  React.useEffect(() => {
    if (!filteredMenu.length) {
      setActiveCategory(null);
      return;
    }
    if (!activeCategory || !filteredMenu.some((c) => c.id === activeCategory)) {
      setActiveCategory(filteredMenu[0].id);
    }
  }, [filteredMenu, activeCategory]);

  if (restaurant.isLoading) {
    return (
      <div className="mx-auto max-w-[1240px] space-y-6">
        <Skeleton className="h-5 w-28" />
        <Skeleton className="h-64 w-full rounded-3xl" />
        <div className="space-y-3">
          <Skeleton className="h-5 w-40" />
          <CardGridSkeleton count={4} />
        </div>
      </div>
    );
  }

  if (restaurant.isError || !restaurant.data) {
    const notFound = (restaurant.error as { status?: number })?.status === 404;
    return (
      <div className="mx-auto max-w-[1240px]">
        <ErrorState
          title={notFound ? "Restaurant not found" : "Could not load this restaurant"}
          message={notFound ? "It may have been removed or the link is incorrect." : (restaurant.error as Error)?.message}
          onRetry={notFound ? undefined : () => void restaurant.refetch()}
        />
        <div className="mt-4 text-center">
          <Button asChild variant="outline">
            <Link href="/restaurants">
              <ArrowLeft aria-hidden /> Back to restaurants
            </Link>
          </Button>
        </div>
      </div>
    );
  }

  const r = restaurant.data;
  const isOpen = r.isOpen;

  return (
    <div className="mx-auto max-w-[1240px] space-y-6 pb-8">
      <Link
        href="/restaurants"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden /> All restaurants
      </Link>

      <RestaurantHeader restaurant={r} />

      {!isOpen && (
        <div role="alert" className="rounded-2xl border border-danger/25 bg-danger-soft p-4 text-sm text-danger-text">
          <strong className="font-semibold">{r.name} is closed right now.</strong> You can read the menu, but items
          cannot be added to your cart until the restaurant reopens.
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_260px]">
        <div className="min-w-0 space-y-8">
          <div className="space-y-3 rounded-2xl border border-border bg-surface p-4 shadow-soft">
            <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                <Input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search dishes on this menu"
                  aria-label="Search dishes"
                  className="pl-9"
                />
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  aria-pressed={vegOnly}
                  onClick={() => setVegOnly((v) => !v)}
                  className={cn(
                    "inline-flex h-9 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                    vegOnly ? "border-success bg-success-soft text-success-text" : "border-border bg-surface text-foreground-secondary hover:bg-muted",
                  )}
                >
                  <Leaf className="h-3.5 w-3.5" aria-hidden /> Veg only
                </button>
                <button
                  type="button"
                  aria-pressed={jainOnly}
                  onClick={() => setJainOnly((v) => !v)}
                  className={cn(
                    "inline-flex h-9 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
                    jainOnly ? "border-success bg-success-soft text-success-text" : "border-border bg-surface text-foreground-secondary hover:bg-muted",
                  )}
                >
                  <Leaf className="h-3.5 w-3.5" aria-hidden /> Jain friendly
                </button>
              </div>
            </div>
            {(search || vegOnly || jainOnly) && (
              <button
                type="button"
                onClick={() => {
                  setSearch("");
                  setVegOnly(false);
                  setJainOnly(false);
                }}
                className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
              >
                <X className="h-3.5 w-3.5" aria-hidden /> Clear dish filters
              </button>
            )}
          </div>

          {menu.isLoading && (
            <div className="space-y-3">
              <Skeleton className="h-6 w-40" />
              <CardGridSkeleton count={4} />
            </div>
          )}

          {menu.isError && (
            <ErrorState
              title="Could not load the menu"
              message={menu.error instanceof Error ? menu.error.message : undefined}
              onRetry={() => void menu.refetch()}
            />
          )}

          {menu.data && filteredMenu.length === 0 && (
            <EmptyState
              icon={<Search />}
              title="No dishes match these filters"
              description="Clear the filters or search for something else on this menu."
            />
          )}

          {filteredMenu.map((category) => (
            <MenuCategory key={category.id} category={category} restaurantOpen={isOpen} cuisines={r.cuisines} />
          ))}
        </div>

        <aside className="hidden lg:block">
          <div className="sticky top-24 space-y-4">
            <nav aria-label="Menu categories" className="rounded-2xl border border-border bg-surface p-3 shadow-soft">
              <p className="px-2 pb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Menu</p>
              <ul className="space-y-0.5">
                {filteredMenu.map((c) => (
                  <li key={c.id}>
                    <a
                      href={`#${c.id}`}
                      onClick={() => setActiveCategory(c.id)}
                      aria-current={activeCategory === c.id ? "true" : undefined}
                      className={cn(
                        "flex items-center justify-between rounded-lg px-2.5 py-2 text-sm transition-colors",
                        activeCategory === c.id ? "bg-primary-soft font-medium text-primary-text" : "text-foreground-secondary hover:bg-muted",
                      )}
                    >
                      <span className="truncate">{c.name}</span>
                      <span className="text-xs text-muted-foreground">{c.dishes.length}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </nav>

            <div className="rounded-2xl border border-border bg-surface p-4 shadow-soft">
              <p className="text-sm font-semibold text-foreground">Not sure what to pick?</p>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                Ask Genie to match dishes here with your taste, budget and allergens.
              </p>
              <Button asChild variant="soft" size="sm" className="mt-3 w-full">
                <Link href={`/genie?q=${encodeURIComponent(`Recommend something from ${r.name}`)}`}>
                  <Sparkles aria-hidden /> Ask Genie
                </Link>
              </Button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
