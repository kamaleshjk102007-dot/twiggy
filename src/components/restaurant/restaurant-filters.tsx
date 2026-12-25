"use client";

import { Leaf, Search, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CUISINES } from "@/constants";
import type { RestaurantFilters as Filters } from "@/types";
import { cn } from "@/lib/utils";

const SORTS: { value: NonNullable<Filters["sort"]>; label: string }[] = [
  { value: "popular", label: "Most popular" },
  { value: "rating", label: "Top rated" },
  { value: "eta", label: "Fastest delivery" },
  { value: "price", label: "Budget friendly" },
];

const BUDGETS = [200, 300, 500, 800];

export function RestaurantFilters({
  filters,
  onChange,
  total,
}: {
  filters: Filters;
  onChange: (next: Filters) => void;
  total?: number;
}) {
  const hasActiveFilters =
    !!filters.q || !!filters.cuisine || !!filters.sort || filters.vegOnly || filters.jainFriendly || !!filters.maxPrice;

  function update(patch: Partial<Filters>) {
    onChange({ ...filters, ...patch });
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-2.5 md:flex-row md:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input
            value={filters.q ?? ""}
            onChange={(e) => update({ q: e.target.value })}
            placeholder="Search by name, cuisine or area"
            aria-label="Search restaurants"
            className="pl-9"
          />
        </div>
        <div className="grid grid-cols-2 gap-2.5 md:w-[420px]">
          <Select
            value={filters.cuisine ?? "all"}
            onValueChange={(v) => update({ cuisine: v === "all" ? undefined : v })}
          >
            <SelectTrigger aria-label="Filter by cuisine">
              <SelectValue placeholder="Cuisine" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All cuisines</SelectItem>
              {CUISINES.map((c) => (
                <SelectItem key={c} value={c}>
                  {c}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filters.sort ?? "popular"} onValueChange={(v) => update({ sort: v as Filters["sort"] })}>
            <SelectTrigger aria-label="Sort restaurants">
              <SelectValue placeholder="Sort" />
            </SelectTrigger>
            <SelectContent>
              {SORTS.map((s) => (
                <SelectItem key={s.value} value={s.value}>
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-pressed={!!filters.vegOnly}
          onClick={() => update({ vegOnly: !filters.vegOnly })}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
            filters.vegOnly ? "border-success bg-success-soft text-success-text" : "border-border bg-surface text-foreground-secondary hover:bg-muted",
          )}
        >
          <Leaf className="h-3.5 w-3.5" aria-hidden /> Pure veg
        </button>
        <button
          type="button"
          aria-pressed={!!filters.jainFriendly}
          onClick={() => update({ jainFriendly: !filters.jainFriendly })}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors",
            filters.jainFriendly ? "border-success bg-success-soft text-success-text" : "border-border bg-surface text-foreground-secondary hover:bg-muted",
          )}
        >
          <Leaf className="h-3.5 w-3.5" aria-hidden /> Jain friendly
        </button>
        <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden />
        {BUDGETS.map((b) => (
          <button
            key={b}
            type="button"
            aria-pressed={filters.maxPrice === b}
            onClick={() => update({ maxPrice: filters.maxPrice === b ? undefined : b })}
            className={cn(
              "inline-flex h-8 items-center rounded-full border px-3 text-xs font-medium transition-colors",
              filters.maxPrice === b
                ? "border-foreground bg-foreground text-brand-foreground"
                : "border-border bg-surface text-foreground-secondary hover:bg-muted",
            )}
          >
            Under ₹{b}
          </button>
        ))}
        {hasActiveFilters && (
          <button
            type="button"
            onClick={() => onChange({})}
            className="inline-flex h-8 items-center gap-1 rounded-full px-2.5 text-xs font-medium text-primary hover:bg-primary-soft"
          >
            <X className="h-3.5 w-3.5" aria-hidden /> Clear
          </button>
        )}
        {typeof total === "number" && (
          <span className="ml-auto text-xs text-muted-foreground">
            {total} restaurant{total === 1 ? "" : "s"}
          </span>
        )}
      </div>
    </div>
  );
}
