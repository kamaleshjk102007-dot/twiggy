/**
 * API configuration.
 *
 * NEXT_PUBLIC_API_URL  Base URL of the FastAPI backend.
 * NEXT_PUBLIC_USE_MOCK "true" enables the development-only mock adapter.
 *                      The mock adapter is never enabled in production builds.
 *
 * API paths live here so the backend contract can be adjusted in one place.
 */

const configuredApiUrl = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

// In development, send API calls through Next.js so the browser never has to
// reach a separate localhost port. next.config.ts proxies /api/* to FastAPI.
export const API_URL = process.env.NODE_ENV === "development" ? "" : configuredApiUrl;

export const USE_MOCK =
  process.env.NEXT_PUBLIC_USE_MOCK === "true" && process.env.NODE_ENV !== "production";

export const ENDPOINTS = {
  auth: {
    signup: "/api/auth/signup",
    login: "/api/auth/login",
    me: "/api/auth/me",
    // Not part of the documented contract yet. Confirm this path with the backend team.
    forgotPassword: "/api/auth/forgot-password",
  },
  accountConnections: {
    status: "/api/auth/connections",
    startChatGPT: "/api/auth/connections/chatgpt/start",
    completeChatGPT: "/api/auth/connections/chatgpt/complete",
    unlinkChatGPT: "/api/auth/connections/chatgpt",
  },
  restaurants: {
    list: "/api/restaurants",
    detail: (id: string) => `/api/restaurants/${id}`,
    menu: (id: string) => `/api/restaurants/${id}/menu`,
  },
  cart: {
    get: "/api/cart",
    items: "/api/cart/items",
    item: (id: string) => `/api/cart/items/${id}`,
  },
  orders: {
    preview: "/api/orders/preview",
    approve: "/api/orders/approve",
    create: "/api/orders",
    list: "/api/orders",
    detail: (id: string) => `/api/orders/${id}`,
    cancel: (id: string) => `/api/orders/${id}/cancel`,
  },
  genie: {
    chat: "/api/genie/chat",
    stream: "/api/genie/chat/stream",
  },
} as const;
