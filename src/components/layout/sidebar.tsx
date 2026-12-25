"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { NAV_ITEMS } from "./nav-items";
import { useUIStore } from "@/stores/ui-store";
import { useAuthStore } from "@/stores/auth-store";
import { cn, initials } from "@/lib/utils";

export function Sidebar() {
  const pathname = usePathname();
  const collapsed = useUIStore((s) => s.sidebarCollapsed);
  const toggle = useUIStore((s) => s.toggleSidebar);
  const hydrateSidebar = useUIStore((s) => s.hydrateSidebar);
  const user = useAuthStore((s) => s.user);

  React.useEffect(() => {
    hydrateSidebar();
  }, [hydrateSidebar]);

  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <aside
      aria-label="Primary"
      data-collapsed={collapsed ? "true" : "false"}
      className={cn(
        "sticky top-16 hidden h-[calc(100dvh-4rem)] shrink-0 flex-col border-r border-border bg-surface transition-[width] duration-200 ease-out md:flex",
        collapsed ? "w-[72px]" : "w-[72px] md:w-[208px] lg:w-[236px]",
      )}
    >
      <nav className="flex flex-1 flex-col gap-1 px-3 py-5">
        {NAV_ITEMS.map((item) => {
          const active = isActive(item.href);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              title={item.label}
              aria-label={item.label}
              aria-current={active ? "page" : undefined}
              className={cn(
                "group relative flex h-10 items-center rounded-xl text-sm font-medium transition-all duration-150",
                collapsed ? "justify-center px-0" : "justify-center px-0 md:justify-start md:gap-3 md:px-3",
                active
                  ? "bg-foreground text-brand-foreground shadow-soft"
                  : "text-foreground-secondary hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon
                className={cn(
                  "h-[18px] w-[18px] shrink-0 transition-transform duration-150 group-hover:scale-105",
                  item.href === "/genie" && !active && "text-primary",
                )}
                aria-hidden
              />
              <span className={cn("truncate", collapsed ? "hidden" : "hidden md:inline")}>
                {item.label}
              </span>
              {item.href === "/genie" && !active && (
                <span
                  aria-hidden
                  className={cn(
                    "ml-auto rounded-md bg-primary-soft px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-primary-text",
                    collapsed ? "hidden" : "hidden md:inline",
                  )}
                >
                  AI
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-border p-3">
        <Link
          href="/profile"
          title="Your profile"
          aria-label="Your profile"
          className={cn(
            "flex items-center rounded-xl transition-colors hover:bg-muted",
            collapsed ? "justify-center p-1" : "justify-center p-1 md:justify-start md:gap-3 md:p-2",
          )}
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-foreground ring-1 ring-border">
            {initials(user?.fullName ?? "Twiggy User")}
          </span>
          <span className={cn("min-w-0 flex-1", collapsed ? "hidden" : "hidden md:block")}>
            <span className="block truncate text-sm font-medium text-foreground">
              {user?.fullName ?? "Guest"}
            </span>
            <span className="block truncate text-xs text-muted-foreground">
              {user?.city || user?.email || ""}
            </span>
          </span>
        </Link>
        <button
          type="button"
          onClick={toggle}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className={cn(
            "mt-2 hidden h-9 w-full items-center rounded-xl text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground md:flex",
            collapsed ? "justify-center px-0" : "gap-3 px-3",
          )}
        >
          {collapsed ? (
            <PanelLeftOpen className="h-4 w-4 shrink-0" aria-hidden />
          ) : (
            <PanelLeftClose className="h-4 w-4 shrink-0" aria-hidden />
          )}
          <span className={cn("truncate", collapsed && "hidden")}>Collapse</span>
        </button>
      </div>
    </aside>
  );
}
