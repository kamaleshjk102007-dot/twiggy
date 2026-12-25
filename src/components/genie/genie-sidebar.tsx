"use client";

import Link from "next/link";
import { MessageSquarePlus, ReceiptText, Trash2, UtensilsCrossed, X } from "lucide-react";
import { Logo } from "@/components/layout/logo";
import { useGenieStore } from "@/stores/genie-store";
import { useAuthStore } from "@/stores/auth-store";
import { cn, initials, timeAgo } from "@/lib/utils";

export function GenieSidebar({
  onNavigate,
  onClose,
  className,
}: {
  onNavigate?: () => void;
  onClose?: () => void;
  className?: string;
}) {
  const conversations = useGenieStore((s) => s.conversations);
  const activeId = useGenieStore((s) => s.activeId);
  const setActive = useGenieStore((s) => s.setActive);
  const createConversation = useGenieStore((s) => s.createConversation);
  const deleteConversation = useGenieStore((s) => s.deleteConversation);
  const user = useAuthStore((s) => s.user);

  return (
    <div className={cn("flex h-full min-h-0 flex-col bg-surface", className)}>
      <div className="flex h-16 shrink-0 items-center justify-between px-5">
        <Link href="/" aria-label="Twiggy home" onClick={onNavigate}>
          <Logo />
        </Link>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close sidebar"
            className="rounded-lg p-2 text-muted-foreground hover:bg-muted hover:text-foreground lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="px-4 pb-3">
        <button
          type="button"
          onClick={() => {
            createConversation();
            onNavigate?.();
          }}
          className="flex h-10 w-full items-center gap-2.5 rounded-xl bg-primary px-3.5 text-sm font-medium text-white shadow-soft transition-colors hover:bg-primary-hover"
        >
          <MessageSquarePlus className="h-4 w-4" aria-hidden /> New conversation
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3 scrollbar-thin">
        <p className="px-2 pb-1.5 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Recent conversations
        </p>
        {conversations.length === 0 ? (
          <p className="px-2 py-3 text-xs leading-relaxed text-muted-foreground">
            No conversations yet. Ask Genie for a meal to start one.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {conversations.slice(0, 15).map((c) => {
              const active = c.id === activeId;
              return (
                <li key={c.id} className="group relative">
                  <button
                    type="button"
                    onClick={() => {
                      setActive(c.id);
                      onNavigate?.();
                    }}
                    aria-current={active ? "true" : undefined}
                    className={cn(
                      "flex w-full flex-col rounded-lg px-2.5 py-2 pr-8 text-left transition-colors",
                      active ? "bg-muted" : "hover:bg-muted/70",
                    )}
                  >
                    <span className={cn("truncate text-sm", active ? "font-medium text-foreground" : "text-foreground-secondary")}>
                      {c.title}
                    </span>
                    <span className="mt-0.5 text-[11px] text-muted-foreground">{timeAgo(c.updatedAt)}</span>
                  </button>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      deleteConversation(c.id);
                    }}
                    aria-label={`Delete conversation ${c.title}`}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-muted-foreground opacity-0 transition-opacity hover:bg-border hover:text-danger focus-visible:opacity-100 group-hover:opacity-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        <p className="px-2 pb-1.5 pt-5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Shortcuts
        </p>
        <nav className="space-y-0.5" aria-label="Genie shortcuts">
          <Link
            href="/orders"
            onClick={onNavigate}
            className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-foreground-secondary transition-colors hover:bg-muted hover:text-foreground"
          >
            <ReceiptText className="h-4 w-4" aria-hidden /> Order history
          </Link>
          <Link
            href="/profile"
            onClick={onNavigate}
            className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-foreground-secondary transition-colors hover:bg-muted hover:text-foreground"
          >
            <UtensilsCrossed className="h-4 w-4" aria-hidden /> Saved preferences
          </Link>
        </nav>
      </div>

      <div className="shrink-0 border-t border-border p-3">
        <Link
          href="/profile"
          onClick={onNavigate}
          className="flex items-center gap-3 rounded-xl p-2 transition-colors hover:bg-muted"
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-foreground">
            {initials(user?.fullName ?? "Twiggy User")}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium text-foreground">{user?.fullName ?? "Your profile"}</span>
            <span className="block truncate text-xs text-muted-foreground">{user?.email ?? ""}</span>
          </span>
        </Link>
      </div>
    </div>
  );
}
