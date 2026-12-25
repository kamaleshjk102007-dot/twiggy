"use client";

import { create } from "zustand";
import { cartApi } from "@/features/cart/api";
import type { Cart } from "@/types";

interface CartState {
  cart: Cart | null;
  loading: boolean;
  mutating: boolean;
  error: string | null;
  load: () => Promise<void>;
  setCart: (cart: Cart) => void;
  addItem: (dishId: string, quantity?: number) => Promise<Cart>;
  updateItem: (itemId: string, quantity: number) => Promise<Cart>;
  removeItem: (itemId: string) => Promise<Cart>;
  reset: () => void;
}

export const useCartStore = create<CartState>((set, get) => ({
  cart: null,
  loading: false,
  mutating: false,
  error: null,

  load: async () => {
    set({ loading: true, error: null });
    try {
      const cart = await cartApi.get();
      set({ cart, loading: false });
    } catch (err) {
      set({
        loading: false,
        error: err instanceof Error ? err.message : "Could not load your cart.",
      });
    }
  },

  setCart: (cart) => set({ cart }),

  addItem: async (dishId, quantity = 1) => {
    set({ mutating: true });
    try {
      const cart = await cartApi.addItem({ dishId, quantity });
      set({ cart });
      return cart;
    } finally {
      set({ mutating: false });
    }
  },

  updateItem: async (itemId, quantity) => {
    set({ mutating: true });
    try {
      // optimistic update for snappy quantity controls
      const prev = get().cart;
      if (prev) {
        const items = prev.items
          .map((i) => (i.id === itemId ? { ...i, quantity } : i))
          .filter((i) => i.quantity > 0);
        set({ cart: { ...prev, items } });
      }
      const cart = await cartApi.updateItem(itemId, quantity);
      set({ cart });
      return cart;
    } catch (err) {
      if (prevExists(get().cart)) {
        // roll back by reloading the authoritative cart
        try {
          set({ cart: await cartApi.get() });
        } catch {
          // keep optimistic state; error is surfaced by the caller
        }
      }
      throw err;
    } finally {
      set({ mutating: false });
    }
  },

  removeItem: async (itemId) => {
    set({ mutating: true });
    try {
      const cart = await cartApi.removeItem(itemId);
      set({ cart });
      return cart;
    } finally {
      set({ mutating: false });
    }
  },

  reset: () => set({ cart: null, loading: false, mutating: false, error: null }),
}));

function prevExists(cart: Cart | null) {
  return cart !== null;
}
