import { Badge } from "@/components/ui/badge";
import { ORDER_STATUS_LABELS } from "@/constants";
import type { OrderStatus } from "@/types";

const VARIANT: Record<OrderStatus, "success" | "primary" | "warning" | "danger" | "default"> = {
  PLACED: "primary",
  ACCEPTED: "primary",
  PREPARING: "warning",
  OUT_FOR_DELIVERY: "warning",
  DELIVERED: "success",
  CANCELLED: "danger",
};

export function OrderStatusBadge({ status }: { status: OrderStatus }) {
  return <Badge variant={VARIANT[status]}>{ORDER_STATUS_LABELS[status]}</Badge>;
}
