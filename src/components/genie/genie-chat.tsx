"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Menu, ShoppingBag, Sparkles } from "lucide-react";
import { GenieSidebar } from "./genie-sidebar";
import { ChatMessage } from "./chat-message";
import { ChatInput } from "./chat-input";
import { SuggestedPrompts } from "./suggested-prompts";
import { CartPanel } from "@/components/cart/cart-panel";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { useGenieStore } from "@/stores/genie-store";
import { useCartStore } from "@/stores/cart-store";
import { useAuthStore } from "@/stores/auth-store";
import { useUIStore } from "@/stores/ui-store";
import { toast } from "@/stores/toast-store";
import { genieApi } from "@/features/genie/api";
import { uid, formatINR } from "@/lib/utils";
import type { ChatMessage as ChatMessageType } from "@/types";

export function GenieChat() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q");

  const conversations = useGenieStore((s) => s.conversations);
  const activeId = useGenieStore((s) => s.activeId);
  const hydrated = useGenieStore((s) => s.hydrated);
  const updateMessage = useGenieStore((s) => s.updateMessage);

  const cartTotal = useCartStore((s) => s.cart?.totals.total ?? 0);
  const cartCount = useCartStore((s) => s.cart?.totalQuantity ?? 0);
  const setCartOpen = useUIStore((s) => s.setCartOpen);
  const user = useAuthStore((s) => s.user);

  const [input, setInput] = React.useState("");
  const [streaming, setStreaming] = React.useState(false);
  const [sidebarOpen, setSidebarOpen] = React.useState(false);
  const streamingRef = React.useRef(false);
  const abortRef = React.useRef<AbortController | null>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const bottomRef = React.useRef<HTMLDivElement>(null);
  const autoScrollRef = React.useRef(true);
  const initialisedRef = React.useRef(false);

  const active = conversations.find((c) => c.id === activeId) ?? null;
  const messages = active?.messages ?? [];

  const send = React.useCallback(async (raw: string) => {
    const text = raw.trim();
    if (!text || streamingRef.current) return;
    streamingRef.current = true;
    setStreaming(true);

    const store = useGenieStore.getState();
    let convId = store.activeId;
    if (!convId || !store.conversations.some((c) => c.id === convId)) {
      convId = store.createConversation();
    }
    const conv = useGenieStore.getState().conversations.find((c) => c.id === convId)!;

    const assistantId = uid("msg");
    const now = new Date().toISOString();
    store.appendMessage(convId, { id: uid("msg"), role: "user", content: text, createdAt: now });
    store.appendMessage(convId, {
      id: assistantId,
      role: "assistant",
      content: "",
      createdAt: now,
      status: "streaming",
      toolExecutions: [],
      recommendations: [],
      confirmation: null,
    });
    setInput("");
    autoScrollRef.current = true;

    const update = (updater: (m: ChatMessageType) => ChatMessageType) =>
      useGenieStore.getState().updateMessage(convId!, assistantId, updater);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await genieApi.stream(
        { conversationId: conv.remoteId, message: text },
        {
          signal: controller.signal,
          onEvent: (event) => {
            switch (event.type) {
              case "start":
                useGenieStore.getState().setRemoteId(convId!, event.conversationId);
                break;
              case "token":
                update((m) => ({ ...m, content: m.content + event.text }));
                break;
              case "tool_start":
                update((m) => ({
                  ...m,
                  toolExecutions: [
                    ...(m.toolExecutions ?? []),
                    {
                      id: event.id,
                      name: event.name,
                      label: event.label,
                      description: event.description,
                      status: "running",
                    },
                  ],
                }));
                break;
              case "tool_end":
                update((m) => ({
                  ...m,
                  toolExecutions: (m.toolExecutions ?? []).map((t) =>
                    t.id === event.id
                      ? {
                          ...t,
                          status: event.status,
                          description: event.description ?? t.description,
                          durationMs: event.durationMs,
                        }
                      : t,
                  ),
                }));
                break;
              case "recommendations":
                update((m) => ({ ...m, recommendations: event.items }));
                break;
              case "confirmation":
                update((m) => ({ ...m, confirmation: event.confirmation }));
                break;
              case "error":
                update((m) => ({ ...m, status: "error", content: event.message }));
                break;
              case "done":
                update((m) => ({ ...m, status: "done" }));
                void useCartStore.getState().load();
                break;
            }
          },
        },
      );

      const current = useGenieStore
        .getState()
        .conversations.find((c) => c.id === convId)
        ?.messages.find((m) => m.id === assistantId);

      if (controller.signal.aborted) {
        update((m) => ({ ...m, status: "done", content: m.content || "Stopped." }));
      } else if (current?.status === "streaming") {
        // Stream ended without an explicit done event
        update((m) => ({ ...m, status: m.content ? "done" : "error" }));
        void useCartStore.getState().load();
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Genie could not respond.";
      update((m) => ({ ...m, status: "error", content: m.content || message }));
      toast.error("Genie could not respond", message);
    } finally {
      abortRef.current = null;
      streamingRef.current = false;
      setStreaming(false);
    }
  }, []);

  const stop = React.useCallback(() => {
    abortRef.current?.abort();
  }, []);

  // Start a conversation from an incoming prompt, e.g. from the home hero
  React.useEffect(() => {
    if (!hydrated || initialisedRef.current) return;
    initialisedRef.current = true;
    if (initialQuery) {
      router.replace("/genie");
      void send(initialQuery);
    }
  }, [hydrated, initialQuery, router, send]);

  // Keep the newest message in view unless the user scrolled up
  React.useEffect(() => {
    if (autoScrollRef.current) {
      bottomRef.current?.scrollIntoView({ block: "end", behavior: "auto" });
    }
  }, [messages.length, messages[messages.length - 1]?.content, messages[messages.length - 1]?.toolExecutions?.length, messages[messages.length - 1]?.confirmation]);

  function handleScroll() {
    const el = scrollRef.current;
    if (!el) return;
    autoScrollRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  }

  function goBack() {
    if (window.history.length > 1) router.back();
    else router.push("/");
  }

  function dismissConfirmation(convId: string, messageId: string) {
    updateMessage(convId, messageId, (m) => ({ ...m, confirmation: null }));
  }

  function markConfirmationPlaced(convId: string, messageId: string, orderId: string) {
    updateMessage(convId, messageId, (m) =>
      m.confirmation ? { ...m, confirmation: { ...m.confirmation, placedOrderId: orderId } } : m,
    );
  }

  // Only the newest preview in a conversation can be approved; older ones are replaced
  const newestConfirmationMessageId = React.useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].confirmation) return messages[i].id;
    }
    return null;
  }, [messages]);

  const firstName = user?.fullName?.split(" ")[0];

  return (
    <div className="flex h-dvh bg-background">
      {/* Left sidebar (desktop) */}
      <aside className="hidden w-[264px] shrink-0 border-r border-border lg:block">
        <GenieSidebar />
      </aside>

      {/* Left sidebar (mobile drawer) */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Conversations">
          <button
            type="button"
            aria-label="Close sidebar"
            onClick={() => setSidebarOpen(false)}
            className="absolute inset-0 bg-black/40 animate-fade-in"
          />
          <div className="absolute inset-y-0 left-0 w-[300px] max-w-[85vw] border-r border-border shadow-lift animate-fade-in">
            <GenieSidebar onNavigate={() => setSidebarOpen(false)} onClose={() => setSidebarOpen(false)} />
          </div>
        </div>
      )}

      {/* Main chat column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center gap-2 border-b border-border bg-surface px-3 sm:gap-3 sm:px-5">
          <button
            type="button"
            onClick={goBack}
            aria-label="Go back"
            title="Go back"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-foreground transition-colors hover:bg-muted"
          >
            <ArrowLeft className="h-[18px] w-[18px]" aria-hidden />
          </button>
          <span aria-hidden className="hidden h-5 w-px bg-border sm:block" />
          <button
            type="button"
            onClick={() => setSidebarOpen(true)}
            aria-label="Open conversations"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-foreground transition-colors hover:bg-muted lg:hidden"
          >
            <Menu className="h-[18px] w-[18px]" aria-hidden />
          </button>
          <div className="min-w-0 flex-1 pl-1">
            <p className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
              Genie
              <span className="rounded-md bg-primary-soft px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-primary-text">
                AI
              </span>
            </p>
            <p className="hidden truncate text-xs text-muted-foreground sm:block">
              Searches real menus, checks your preferences and never orders without your approval.
            </p>
          </div>
          <ThemeToggle />
          <button
            type="button"
            onClick={() => setCartOpen(true)}
            className="relative inline-flex h-10 shrink-0 items-center gap-2 rounded-xl border border-border bg-surface px-3 text-sm font-medium text-foreground transition-colors hover:bg-muted xl:hidden"
            aria-label={`Open cart, ${cartCount} items, total ${formatINR(cartTotal)}`}
          >
            <ShoppingBag className="h-4 w-4" aria-hidden />
            <span className="tabular-nums">{cartCount > 0 ? formatINR(cartTotal) : "Cart"}</span>
            {cartCount > 0 && (
              <span className="absolute -right-1.5 -top-1.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-bold text-white">
                {cartCount}
              </span>
            )}
          </button>
        </header>

        <div
          ref={scrollRef}
          onScroll={handleScroll}
          className="min-h-0 flex-1 overflow-y-auto scrollbar-thin"
        >
          {messages.length === 0 ? (
            <WelcomeState
              firstName={firstName}
              onSelect={(p) => void send(p)}
              disabled={streaming || !hydrated}
            />
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6 sm:px-6">
              {messages.map((m) => (
                <ChatMessage
                  key={m.id}
                  message={m}
                  isNewestConfirmation={m.id === newestConfirmationMessageId}
                  onDismissConfirmation={active ? () => dismissConfirmation(active.id, m.id) : undefined}
                  onConfirmationPlaced={
                    active ? (orderId) => markConfirmationPlaced(active.id, m.id, orderId) : undefined
                  }
                />
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        <div className="shrink-0 border-t border-border/70 bg-background px-4 pb-4 pt-3 sm:px-6">
          <div className="mx-auto w-full max-w-3xl space-y-2.5">
            {messages.length > 0 && (
              <SuggestedPrompts
                onSelect={(p) => void send(p)}
                disabled={streaming}
                prompts={["Make it two", "Something cheaper", "Show me my cart", "Track my order"]}
              />
            )}
            <ChatInput
              value={input}
              onChange={setInput}
              onSend={(text) => void send(text)}
              onStop={stop}
              streaming={streaming}
              autoFocus
            />
            <p className="text-center text-[11px] text-muted-foreground">
              Genie can make mistakes. Check dietary and allergen details before you order.
            </p>
          </div>
        </div>
      </div>

      {/* Right sidebar: live cart (desktop) */}
      <aside className="hidden w-[340px] shrink-0 flex-col border-l border-border bg-surface xl:flex">
        <div className="flex h-16 shrink-0 items-center justify-between border-b border-border px-5">
          <h2 className="text-sm font-semibold text-foreground">Live cart</h2>
          <Link href="/cart" className="text-xs font-medium text-primary hover:underline">
            Full cart
          </Link>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden px-5 py-4">
          <CartPanel />
        </div>
      </aside>
    </div>
  );
}

function WelcomeState({
  firstName,
  onSelect,
  disabled,
}: {
  firstName?: string;
  onSelect: (prompt: string) => void;
  disabled?: boolean;
}) {
  return (
    <div className="mx-auto flex min-h-full w-full max-w-2xl flex-col justify-center px-5 py-10 sm:px-6">
      <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary text-white shadow-soft">
        <Sparkles className="h-6 w-6" aria-hidden />
      </span>
      <h1 className="mt-5 text-2xl font-semibold tracking-[-0.025em] text-foreground sm:text-[28px]">
        {firstName ? `Hi ${firstName}. What are you craving?` : "What are you craving?"}
      </h1>
      <p className="mt-2 max-w-lg text-sm leading-relaxed text-muted-foreground sm:text-[15px]">
        Describe your meal in your own words: taste, budget, time, diet and allergens. Genie searches
        restaurants, inspects menus and shows every step before it adds anything to your cart.
      </p>
      <div className="mt-6">
        <p className="mb-2 text-xs font-medium text-muted-foreground">Try one of these</p>
        <SuggestedPrompts onSelect={onSelect} disabled={disabled} />
      </div>
    </div>
  );
}
