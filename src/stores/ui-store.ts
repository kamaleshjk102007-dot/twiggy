"use client";

import { create } from "zustand";

const SIDEBAR_KEY = "twiggy:sidebar-collapsed";

function readCollapsed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === "1";
  } catch {
    return false;
  }
}

interface UIState {
  cartOpen: boolean;
  setCartOpen: (open: boolean) => void;
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (collapsed: boolean) => void;
  hydrateSidebar: () => void;
  toggleSidebar: () => void;
}

export const useUIStore = create<UIState>((set) => ({
  cartOpen: false,
  setCartOpen: (cartOpen) => set({ cartOpen }),
  sidebarCollapsed: false,
  setSidebarCollapsed: (sidebarCollapsed) => {
    try {
      window.localStorage.setItem(SIDEBAR_KEY, sidebarCollapsed ? "1" : "0");
    } catch {
      // ignore storage errors
    }
    set({ sidebarCollapsed });
  },
  hydrateSidebar: () => {
    set({ sidebarCollapsed: readCollapsed() });
  },
  toggleSidebar: () =>
    set((s) => {
      const next = !s.sidebarCollapsed;
      try {
        window.localStorage.setItem(SIDEBAR_KEY, next ? "1" : "0");
      } catch {
        // ignore storage errors
      }
      return { sidebarCollapsed: next };
    }),
}));
