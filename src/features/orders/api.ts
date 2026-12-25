import { apiJson } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";
import type { Order, OrderPreview } from "@/types";

export interface PlaceOrderInput {
  confirmationId: string;
  addressId?: string;
}

export interface ApproveOrderInput {
  confirmationId: string;
  approvedTotal: number;
  extraApprovedTotal?: number;
  addressId?: string;
}

export const ordersApi = {
  preview: () => apiJson<OrderPreview>(ENDPOINTS.orders.preview, { method: "POST", body: {} }),

  approve: (input: ApproveOrderInput) =>
    apiJson<{
      confirmationId: string;
      approvedAt: string;
      total: number;
      extraChargeApproved: boolean;
      expiresAt: string;
      status: string;
    }>(ENDPOINTS.orders.approve, { method: "POST", body: input }),

  create: (input: PlaceOrderInput) =>
    apiJson<Order>(ENDPOINTS.orders.create, { method: "POST", body: input }),

  list: () => apiJson<Order[]>(ENDPOINTS.orders.list),

  detail: (id: string) => apiJson<Order>(ENDPOINTS.orders.detail(id)),

  cancel: (id: string) =>
    apiJson<Order>(ENDPOINTS.orders.cancel(id), { method: "POST", body: {} }),
};
