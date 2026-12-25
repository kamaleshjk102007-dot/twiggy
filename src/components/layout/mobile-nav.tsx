"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Home, ReceiptText, Sparkles, UserRound, ShoppingBag } from "lucide-react";
import { useCartStore } from "@/stores/cart-store";
import { cn } from "@/lib/utils";

export function MobileNav() {
  const pathname = usePathname();
  const totalQuantity = useCartStore((s) => s.cart?.totalQuantity ?? 0);

  const linkClass = (href: string) => {
    const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
    return cn(
      "flex h-12 flex-col items-center justify-center gap-0.5 rounded-xl text-[10px] font-medium transition-colors",
      active ? "text-primary" : "text-muted-foreground",
    );
  };

  return (
    <nav
      aria-label="Primary mobile"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-surface/90 pb-[env(safe-area-inset-bottom)] backdrop-blur-lg md:hidden"
    >
      <div className="grid grid-cols-5 items-center px-2 py-1.5">
        <Link href="/" className={linkClass("/")} aria-current={pathname === "/" ? "page" : undefined}>
          <Home className="h-5 w-5" aria-hidden />
          Home
        </Link>
        <Link href="/restaurants" className={linkClass("/restaurants")}>
          <ShoppingBag className="h-5 w-5" aria-hidden />
          Discover
        </Link>
        <Link
          href="/genie"
          aria-label="Genie, AI assistant"
          className="mx-auto -mt-6 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary text-white shadow-lift transition-transform active:scale-95"
        >
          <Sparkles className="h-6 w-6" aria-hidden />
        </Link>
        <Link href="/orders" className={linkClass("/orders")}>
          <ReceiptText className="h-5 w-5" aria-hidden />
          Orders
        </Link>
        <Link href="/profile" className={linkClass("/profile")} aria-label="Profile">
          <span className="relative">
            <UserRound className="h-5 w-5" aria-hidden />
            {totalQuantity > 0 && (
              <span className="absolute -right-2.5 -top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[9px] font-bold text-white">
                {totalQuantity > 9 ? "9+" : totalQuantity}
              </span>
            )}
          </span>
          Profile
        </Link>
      </div>
    </nav>
  );
}
