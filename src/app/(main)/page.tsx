"use client";

import * as React from "react";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, MapPin, Search, UtensilsCrossed } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RestaurantRow } from "@/components/restaurant/restaurant-row";
import { EmptyState, ErrorState } from "@/components/common/states";
import { useRestaurants } from "@/features/restaurants/hooks";
import { useAuthStore } from "@/stores/auth-store";
import { getRestaurantImage } from "@/lib/food-images";

const CUISINE_CARDS = [
  { name: "North Indian", image: "/images/food-01-indian.jpg" },
  { name: "South Indian", image: "/images/food-02-indian.jpg" },
  { name: "Biryani", image: "/images/food-05-biryani.jpg" },
  { name: "Chinese", image: "/images/food-17-noodles.jpg" },
  { name: "Pizza", image: "/images/food-07-pizza.jpg" },
  { name: "Desserts", image: "/images/food-15-dessert.jpg" },
];

export default function HomePage() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const [query, setQuery] = React.useState("");
  const heroImageRef = React.useRef<HTMLDivElement>(null);

  const popular = useRestaurants({ sort: "popular" });
  const topRated = useRestaurants({ sort: "rating", openNow: true });
  const budget = useRestaurants({ sort: "price", maxPrice: 300, openNow: true });
  const quick = useRestaurants({ sort: "eta", openNow: true });
  const hasDietaryPicks = user?.dietaryPreference === "vegetarian" || user?.dietaryPreference === "jain";
  const dietaryPicks = useRestaurants({
    openNow: true,
    vegOnly: hasDietaryPicks,
    jainFriendly: user?.dietaryPreference === "jain" ? true : undefined,
    sort: "rating",
  });

  const imageMaps = React.useMemo(() => {
    const used = new Set<string>();
    const mapFor = (list?: { id: string; name: string; image: string; cuisines: string[] }[]) => {
      const map = new Map<string, string>();
      if (!list) return map;
      for (const restaurant of list) {
        map.set(String(restaurant.id), getRestaurantImage(restaurant, { width: 720, height: 450, used }));
      }
      return map;
    };

    return {
      popular: mapFor(popular.data?.slice(0, 12)),
      topRated: mapFor(topRated.data?.slice(0, 8)),
      dietary: mapFor(dietaryPicks.data?.slice(0, 8)),
      budget: mapFor(budget.data?.slice(0, 8)),
      quick: mapFor(quick.data?.slice(0, 8)),
    };
  }, [popular.data, topRated.data, dietaryPicks.data, budget.data, quick.data]);

  function searchRestaurants(value = query) {
    const search = value.trim();
    router.push(search ? `/restaurants?q=${encodeURIComponent(search)}` : "/restaurants");
  }

  function handleHeroPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    const image = heroImageRef.current;
    if (!image || event.pointerType !== "mouse" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const bounds = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width - 0.5;
    const y = (event.clientY - bounds.top) / bounds.height - 0.5;
    image.style.transform =
      "perspective(1100px) rotateX(" +
      (-y * 6).toFixed(2) +
      "deg) rotateY(" +
      (x * 8).toFixed(2) +
      "deg) scale(1.055)";
  }

  function resetHeroPointer() {
    if (heroImageRef.current) heroImageRef.current.style.transform = "";
  }

  function handleCuisinePointerMove(event: React.PointerEvent<HTMLAnchorElement>) {
    if (event.pointerType !== "mouse" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const bounds = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width - 0.5;
    const y = (event.clientY - bounds.top) / bounds.height - 0.5;
    event.currentTarget.style.transform =
      "perspective(900px) rotateX(" +
      (-y * 6).toFixed(2) +
      "deg) rotateY(" +
      (x * 8).toFixed(2) +
      "deg) translateY(-2px)";
  }

  function resetCuisinePointer(event: React.PointerEvent<HTMLAnchorElement>) {
    event.currentTarget.style.transform = "";
  }

  const allFailed = popular.isError && topRated.isError && budget.isError && quick.isError;

  return (
    <div className="mx-auto max-w-[1240px] space-y-11 pb-8 sm:space-y-12">
      <section className="grid overflow-hidden rounded-[28px] border border-border bg-surface shadow-card lg:min-h-[440px] lg:grid-cols-[1.08fr_.92fr]">
        <div className="relative order-2 flex min-w-0 flex-col justify-center px-5 py-7 sm:px-9 sm:py-9 lg:order-1 lg:px-12 lg:py-12">
          <Link
            href="/profile"
            title="Set your delivery location in your profile"
            className="mb-5 inline-flex min-h-10 w-fit items-center gap-2 rounded-full border border-border bg-background px-3.5 text-sm font-medium text-foreground-secondary transition-colors hover:border-border-strong hover:bg-muted"
          >
            <MapPin className="h-4 w-4 text-primary" aria-hidden />
            <span>{user?.city ? `Delivering to ${user.city}` : "Set your delivery location"}</span>
          </Link>

          <h1 className="max-w-[560px] text-balance font-display text-4xl font-semibold leading-[1.04] tracking-[-0.035em] text-foreground sm:text-5xl lg:text-6xl">
            Good food,
            <br className="hidden sm:block" /> close to home.
          </h1>
          <p className="mt-4 max-w-md text-base leading-7 text-foreground-secondary">
            Compare local restaurants by cuisine, price and delivery time.
          </p>

          <form
            role="search"
            onSubmit={(event) => {
              event.preventDefault();
              searchRestaurants();
            }}
            className="mt-7 flex items-center gap-2 rounded-2xl border border-border-strong bg-surface p-1.5 pl-4 shadow-soft transition-[color,background-color,border-color,box-shadow,transform] focus-within:border-primary focus-within:ring-4 focus-within:ring-primary/15"
          >
            <Search className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search restaurants or cuisines"
              aria-label="Search restaurants or cuisines"
              className="h-11 min-w-0 flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground"
            />
            <Button type="submit" className="h-11 shrink-0 px-4 sm:px-5">
              <span className="hidden sm:inline">Search</span>
              <Search className="sm:hidden" aria-hidden />
            </Button>
          </form>

          <div className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-2.5">
            <span className="mr-1 text-xs font-medium text-muted-foreground">Try</span>
            {["Biryani", "South Indian", "Pizza"].map((cuisine) => (
              <Link
                key={cuisine}
                href={`/restaurants?cuisine=${encodeURIComponent(cuisine)}`}
                className="inline-flex min-h-9 items-center rounded-full border border-border bg-background px-3.5 text-xs font-medium text-foreground-secondary transition-colors hover:border-primary/40 hover:bg-primary-soft hover:text-primary-text"
              >
                {cuisine}
              </Link>
            ))}
          </div>

          <Link
            href="/genie"
            className="mt-5 inline-flex min-h-10 w-fit items-center gap-2 text-sm font-medium text-primary transition-colors hover:text-primary-hover"
          >
            Not sure what to order? Ask Genie <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>

        <div
          className="relative order-1 h-[190px] overflow-hidden bg-muted [perspective:1100px] sm:h-[260px] lg:order-2 lg:h-auto lg:min-h-[440px]"
          onPointerMove={handleHeroPointerMove}
          onPointerLeave={resetHeroPointer}
        >
          <div
            ref={heroImageRef}
            className="absolute inset-0 [transform:perspective(1100px)_rotateX(0deg)_rotateY(0deg)_scale(1.04)] [transform-style:preserve-3d] will-change-transform transition-transform duration-300 ease-out motion-reduce:transition-none"
          >
            <Image
              src="/images/hero.jpg"
              alt="A selection of plated dishes on a wooden table"
              fill
              priority
              sizes="(max-width: 1023px) 100vw, 46vw"
              className="object-cover object-center brightness-110 saturate-110 transition-[filter] duration-300 lg:object-[58%_center] dark:brightness-100 dark:saturate-100"
            />
          </div>
          <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/15 via-transparent to-transparent dark:from-black/30" />
          <Link
            href="/restaurants"
            className="absolute bottom-4 right-4 inline-flex min-h-11 items-center gap-2 rounded-xl border border-white/70 bg-white/95 px-4 text-sm font-semibold text-neutral-900 shadow-lg backdrop-blur-sm transition-transform hover:-translate-y-0.5 sm:bottom-6 sm:right-6"
          >
            Browse restaurants <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>
      </section>

      <section aria-labelledby="cuisines-heading">
        <div className="mb-4 flex items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-[0.14em] text-primary">Find something good</p>
            <h2 id="cuisines-heading" className="mt-1 text-xl font-semibold tracking-[-0.02em] text-foreground sm:text-2xl">
              Browse by cuisine
            </h2>
          </div>
          <Link
            href="/restaurants"
            className="inline-flex min-h-10 shrink-0 items-center gap-1.5 text-sm font-medium text-foreground-secondary transition-colors hover:text-primary"
          >
            All restaurants <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {CUISINE_CARDS.map((cuisine) => (
            <Link
              key={cuisine.name}
              href={`/restaurants?cuisine=${encodeURIComponent(cuisine.name)}`}
              aria-label={`Browse ${cuisine.name} restaurants`}
              className="group relative isolate aspect-[1.3] overflow-hidden rounded-2xl border border-border bg-muted shadow-soft will-change-transform transition-[transform,box-shadow,border-color] duration-200 hover:shadow-lift focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 motion-reduce:transition-none"
              onPointerMove={handleCuisinePointerMove}
              onPointerLeave={resetCuisinePointer}
            >
              <Image
                src={cuisine.image}
                alt=""
                fill
                sizes="(max-width: 639px) 50vw, (max-width: 1023px) 33vw, 17vw"
                className="object-cover transition-[filter] duration-300 ease-out group-hover:brightness-110"
              />
              <span className="absolute inset-0 bg-gradient-to-t from-black/75 via-black/10 to-transparent" aria-hidden />
              <span className="absolute inset-x-3 bottom-3 flex items-center justify-between gap-2 text-left text-sm font-semibold text-white sm:inset-x-3.5 sm:bottom-3.5 sm:text-base">
                {cuisine.name}
                <ArrowRight className="h-4 w-4 shrink-0 transition-transform group-hover:translate-x-0.5" aria-hidden />
              </span>
            </Link>
          ))}
        </div>
      </section>

      {allFailed ? (
        <ErrorState
          title="Could not load restaurants"
          message={popular.error instanceof Error ? popular.error.message : "Check your connection and try again."}
          onRetry={() => {
            void popular.refetch();
            void topRated.refetch();
            void budget.refetch();
            void quick.refetch();
            void dietaryPicks.refetch();
          }}
        />
      ) : (
        <div className="space-y-11 sm:space-y-12">
          <RestaurantRow
            title="Popular near you"
            subtitle={`Restaurants delivering to ${user?.city || "your area"}`}
            href="/restaurants"
            restaurants={popular.data?.slice(0, 12)}
            imageMap={imageMaps.popular}
            loading={popular.isLoading}
          />

          <RestaurantRow
            title="Top-rated restaurants"
            subtitle="Highly rated kitchens taking orders now"
            href="/restaurants?sort=rating"
            restaurants={topRated.data?.slice(0, 8)}
            imageMap={imageMaps.topRated}
            loading={topRated.isLoading}
          />

          {hasDietaryPicks && (
            <RestaurantRow
              title={user?.dietaryPreference === "jain" ? "Jain-friendly kitchens" : "Vegetarian kitchens"}
              subtitle="Open restaurants that match your saved food preference"
              href="/restaurants"
              restaurants={dietaryPicks.data?.slice(0, 8)}
              imageMap={imageMaps.dietary}
              loading={dietaryPicks.isLoading}
            />
          )}

          <RestaurantRow
            title="Good meals under ₹300"
            subtitle="Restaurants with dishes in your budget"
            href="/restaurants?maxPrice=300&sort=price"
            restaurants={budget.data?.slice(0, 8)}
            imageMap={imageMaps.budget}
            loading={budget.isLoading}
          />

          <RestaurantRow
            title="Arriving sooner"
            subtitle="Sorted by estimated delivery time"
            href="/restaurants?sort=eta"
            restaurants={quick.data?.slice(0, 8)}
            imageMap={imageMaps.quick}
            loading={quick.isLoading}
          />

          {!popular.isLoading && popular.data?.length === 0 && (
            <EmptyState
              icon={<UtensilsCrossed />}
              title="No restaurants are open right now"
              description="Browse all restaurants and check back when more kitchens are taking orders."
              action={
                <Button asChild variant="outline">
                  <Link href="/restaurants">Browse all restaurants</Link>
                </Button>
              }
            />
          )}
        </div>
      )}
    </div>
  );
}
