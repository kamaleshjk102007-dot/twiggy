"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { MapPin, Search, ShoppingBag } from "lucide-react";
import { Logo } from "./logo";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { useAuthStore } from "@/stores/auth-store";
import { useCartStore } from "@/stores/cart-store";
import { useUIStore } from "@/stores/ui-store";

export function Header() {
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const totalQuantity = useCartStore((s) => s.cart?.totalQuantity ?? 0);
  const setCartOpen = useUIStore((s) => s.setCartOpen);
  const [query, setQuery] = React.useState("");

  function onSearch(e: React.FormEvent) {
    e.preventDefault();
    const q = query.trim();
    router.push(q ? `/restaurants?q=${encodeURIComponent(q)}` : "/restaurants");
  }

  return (
    <header className="sticky top-0 z-40 w-full border-b border-border bg-surface/85 backdrop-blur-lg">
      <div className="mx-auto flex h-16 w-full max-w-[1680px] items-center gap-2.5 px-4 sm:gap-4 sm:px-6 lg:px-8">
        <Link href="/" className="shrink-0" aria-label="Twiggy home">
          <Logo />
        </Link>

        <Link
          href="/profile"
          className="hidden min-w-0 shrink-0 items-center gap-2 rounded-xl px-2.5 py-1.5 transition-colors hover:bg-muted lg:flex"
          title="Change your delivery location in your profile"
        >
          <MapPin className="h-4 w-4 shrink-0 text-primary" aria-hidden />
          <span className="min-w-0">
            <span className="block text-[11px] leading-3 text-muted-foreground">Deliver to</span>
            <span className="block max-w-[150px] truncate text-sm font-medium leading-5 text-foreground">
              {user?.city || "Set location"}
            </span>
          </span>
        </Link>

        <form onSubmit={onSearch} role="search" className="relative min-w-0 flex-1 md:mx-auto md:max-w-2xl">
          <Search
            className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search restaurants, cuisines or dishes"
            aria-label="Search restaurants"
            className="h-10 w-full rounded-xl border border-transparent bg-muted pl-10 pr-3 text-sm text-foreground transition-colors placeholder:text-muted-foreground hover:bg-muted-hover focus:border-primary focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
        </form>

        <div className="flex shrink-0 items-center gap-2">
          <ThemeToggle />

          <button
            type="button"
            onClick={() => setCartOpen(true)}
            aria-label={`Open cart${totalQuantity ? `, ${totalQuantity} item${totalQuantity === 1 ? "" : "s"}` : ""}`}
            className="relative inline-flex h-10 shrink-0 items-center gap-2 rounded-xl border border-border bg-surface px-3 text-sm font-medium text-foreground transition-colors hover:bg-muted"
          >
            <ShoppingBag className="h-[18px] w-[18px]" aria-hidden />
            <span className="hidden sm:inline">Cart</span>
            {totalQuantity > 0 && (
              <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1.5 text-[11px] font-bold leading-none text-white animate-scale-in">
                {totalQuantity > 99 ? "99+" : totalQuantity}
              </span>
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
