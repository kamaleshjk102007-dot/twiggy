"use client";

import { create } from "zustand";
import type { User } from "@/types";

type AuthStatus = "loading" | "authenticated" | "guest";

interface AuthState {
  user: User | null;
  status: AuthStatus;
  /** True while a login/signup form navigates itself after authentication. */
  authNavigating: boolean;
  setUser: (user: User) => void;
  setGuest: () => void;
  logout: () => void;
  setAuthNavigating: (value: boolean) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  status: "loading",
  authNavigating: false,
  setUser: (user) => set({ user, status: "authenticated" }),
  setGuest: () => set({ user: null, status: "guest" }),
  logout: () => set({ user: null, status: "guest", authNavigating: false }),
  setAuthNavigating: (value) => set({ authNavigating: value }),
}));
