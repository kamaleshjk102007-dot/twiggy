import { apiJson } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";
import type { AddCartItemInput, Cart } from "@/types";

export const cartApi = {
  get: () => apiJson<Cart>(ENDPOINTS.cart.get),

  addItem: (input: AddCartItemInput) =>
    apiJson<Cart>(ENDPOINTS.cart.items, {
      method: "POST",
      body: { dishId: input.dishId, quantity: input.quantity ?? 1 },
    }),

  updateItem: (itemId: string, quantity: number) =>
    apiJson<Cart>(ENDPOINTS.cart.item(itemId), { method: "PATCH", body: { quantity } }),

  removeItem: (itemId: string) =>
    apiJson<Cart>(ENDPOINTS.cart.item(itemId), { method: "DELETE" }),
};
