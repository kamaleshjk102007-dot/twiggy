"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ShoppingBag, X } from "lucide-react";
import { CartPanel } from "@/components/cart/cart-panel";
import { useUIStore } from "@/stores/ui-store";

export function CartDrawer() {
  const open = useUIStore((s) => s.cartOpen);
  const setOpen = useUIStore((s) => s.setCartOpen);

  return (
    <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 backdrop-blur-[2px] data-[state=open]:animate-fade-in" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-md flex-col border-l border-border bg-surface shadow-lift outline-none data-[state=open]:animate-slide-up sm:data-[state=open]:animate-fade-in"
        >
          <div className="flex h-16 shrink-0 items-center justify-between border-b border-border px-5">
            <DialogPrimitive.Title className="flex items-center gap-2 text-base font-semibold text-foreground">
              <ShoppingBag className="h-4 w-4 text-primary" aria-hidden /> Your cart
            </DialogPrimitive.Title>
            <DialogPrimitive.Close
              className="rounded-lg p-2 text-muted-foreground hover:bg-muted hover:text-foreground"
              aria-label="Close cart"
            >
              <X className="h-4 w-4" />
            </DialogPrimitive.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden px-5 py-4">
            <CartPanel onNavigate={() => setOpen(false)} />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
