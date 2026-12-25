"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ordersApi, type ApproveOrderInput, type PlaceOrderInput } from "./api";

export const orderKeys = {
  all: ["orders"] as const,
  list: ["orders", "list"] as const,
  detail: (id: string) => ["orders", "detail", id] as const,
};

export function useOrders() {
  return useQuery({
    queryKey: orderKeys.list,
    queryFn: () => ordersApi.list(),
  });
}

export function useOrder(id: string) {
  return useQuery({
    queryKey: orderKeys.detail(id),
    queryFn: () => ordersApi.detail(id),
    enabled: !!id,
    // Poll while the order is still in progress. Replace with SSE/WebSocket when the backend supports it.
    refetchIntervalInBackground: true,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || status === "DELIVERED" || status === "CANCELLED") return false;
      return 8000;
    },
  });
}

export function usePlaceOrder() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: PlaceOrderInput) => ordersApi.create(input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: orderKeys.all });
    },
  });
}

export function useApproveOrder() {
  return useMutation({
    mutationFn: (input: ApproveOrderInput) => ordersApi.approve(input),
  });
}

export function useCancelOrder() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => ordersApi.cancel(id),
    onSuccess: (order) => {
      queryClient.setQueryData(orderKeys.detail(order.id), order);
      void queryClient.invalidateQueries({ queryKey: orderKeys.list });
    },
  });
}
