"use client";

import { useQuery } from "@tanstack/react-query";
import { restaurantsApi } from "./api";
import type { RestaurantFilters } from "@/types";

export const restaurantKeys = {
  all: ["restaurants"] as const,
  list: (filters: RestaurantFilters) => ["restaurants", "list", filters] as const,
  detail: (id: string) => ["restaurants", "detail", id] as const,
  menu: (id: string) => ["restaurants", "menu", id] as const,
};

export function useRestaurants(filters: RestaurantFilters = {}) {
  return useQuery({
    queryKey: restaurantKeys.list(filters),
    queryFn: () => restaurantsApi.list(filters),
  });
}

export function useRestaurant(id: string) {
  return useQuery({
    queryKey: restaurantKeys.detail(id),
    queryFn: () => restaurantsApi.detail(id),
    enabled: !!id,
  });
}

export function useRestaurantMenu(id: string) {
  return useQuery({
    queryKey: restaurantKeys.menu(id),
    queryFn: () => restaurantsApi.menu(id),
    enabled: !!id,
  });
}
