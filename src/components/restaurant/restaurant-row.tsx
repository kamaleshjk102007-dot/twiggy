import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { RestaurantCard } from "./restaurant-card";
import { Skeleton } from "@/components/ui/skeleton";
import { getRestaurantImage } from "@/lib/food-images";
import type { Restaurant } from "@/types";

export function RestaurantRow({
  title,
  subtitle,
  href,
  restaurants,
  imageMap,
  loading,
}: {
  title: string;
  subtitle?: string;
  href?: string;
  restaurants?: Restaurant[];
  /** Optional pre-assigned non-repeating photo URLs keyed by restaurant ID. */
  imageMap?: Map<string, string>;
  loading?: boolean;
}) {
  if (!loading && !restaurants?.length) return null;

  const localUsed = new Set<string>();

  return (
    <section aria-label={title}>
      <div className="mb-3.5 flex items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.015em] text-foreground sm:text-xl">{title}</h2>
          {subtitle && <p className="mt-0.5 text-sm text-muted-foreground">{subtitle}</p>}
        </div>
        {href && (
          <Link
            href={href}
            className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-primary transition-colors hover:text-primary-hover hover:underline"
          >
            See all <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        )}
      </div>

      {loading ? (
        <div className="flex gap-4 overflow-hidden">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="w-[276px] shrink-0 overflow-hidden rounded-2xl border border-border bg-surface">
              <Skeleton className="h-[172px] w-full rounded-none" />
              <div className="space-y-2 p-4">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-3 w-1/2" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="-mx-4 flex snap-x snap-mandatory gap-4 overflow-x-auto px-4 pb-2 scrollbar-thin sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
          {restaurants?.map((r) => {
            const url =
              imageMap?.get(String(r.id)) ?? getRestaurantImage(r, { width: 720, height: 450, used: localUsed });
            return <RestaurantCard key={r.id} restaurant={r} imageUrl={url} className="w-[276px] shrink-0 snap-start" />;
          })}
        </div>
      )}
    </section>
  );
}
