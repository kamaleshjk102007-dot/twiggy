"use client";

import { usePathname } from "next/navigation";
import { Sidebar } from "./sidebar";
import { Header } from "./header";
import { MobileNav } from "./mobile-nav";
import { CartDrawer } from "./cart-drawer";

export function MainLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isGenie = pathname.startsWith("/genie");

  if (isGenie) {
    // Genie is a full-height three-column workspace with its own header and sidebar.
    return (
      <>
        <main className="h-dvh overflow-hidden">{children}</main>
        <CartDrawer />
      </>
    );
  }

  return (
    <div className="flex min-h-dvh flex-col bg-background">
      <Header />
      <div className="flex flex-1">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <main className="flex-1 px-4 pb-24 pt-6 sm:px-6 md:pb-10 lg:px-8 animate-fade-in">{children}</main>
        </div>
      </div>
      <MobileNav />
      <CartDrawer />
    </div>
  );
}
