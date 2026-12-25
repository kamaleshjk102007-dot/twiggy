import { apiJson } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";
import type { MenuCategory, Restaurant, RestaurantDetail, RestaurantFilters } from "@/types";

function toQuery(filters: RestaurantFilters) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value === undefined || value === null || value === "" || value === false) return;
    params.set(key, String(value));
  });
  const s = params.toString();
  return s ? `?${s}` : "";
}

export const restaurantsApi = {
  list: async (filters: RestaurantFilters = {}): Promise<Restaurant[]> => {
    const data = await apiJson<Restaurant[] | { items: Restaurant[] }>(
      `${ENDPOINTS.restaurants.list}${toQuery(filters)}`,
    );
    return Array.isArray(data) ? data : data.items;
  },

  detail: (id: string) => apiJson<RestaurantDetail>(ENDPOINTS.restaurants.detail(id)),

  menu: (id: string) => apiJson<MenuCategory[]>(ENDPOINTS.restaurants.menu(id)),
};
