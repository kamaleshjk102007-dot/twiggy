export type DietaryPreference = "vegetarian" | "non-vegetarian" | "jain" | "eggetarian";

export type Allergen =
  | "peanuts"
  | "dairy"
  | "gluten"
  | "soy"
  | "shellfish"
  | "egg"
  | "tree nuts"
  | "other";

export type SpiceLevel = 0 | 1 | 2 | 3;

export interface GeoPoint {
  lat: number;
  lng: number;
}

export interface Address {
  id: string;
  label: string;
  line1: string;
  city: string;
  pincode?: string;
  isDefault: boolean;
  lat?: number;
  lng?: number;
}

export interface User {
  id: string;
  fullName: string;
  email: string;
  phone: string;
  address: string;
  city: string;
  dietaryPreference: DietaryPreference;
  allergens: Allergen[];
  otherAllergen?: string;
  defaultBudget: number;
  addresses: Address[];
}

export interface AuthResponse {
  accessToken: string;
  user: User;
}

export interface Restaurant {
  id: string;
  name: string;
  image: string;
  cuisines: string[];
  rating: number;
  ratingCount: number;
  deliveryEtaMinutes: number;
  deliveryFee: number;
  isOpen: boolean;
  priceForTwo: number;
  area: string;
  vegOnly: boolean;
  jainFriendly: boolean;
  tags: string[];
  /** Restaurant coordinates, used for delivery tracking maps. */
  location?: GeoPoint;
}

export interface Dish {
  id: string;
  restaurantId: string;
  name: string;
  description: string;
  image: string;
  price: number;
  category: string;
  isVeg: boolean;
  isJainFriendly: boolean;
  spiceLevel: SpiceLevel;
  allergens: Allergen[];
  prepTimeMinutes: number;
  rating: number;
  isAvailable: boolean;
  /** True only when the backend has verified the dietary classification. */
  dietaryVerified: boolean;
  /** True only when the backend has verified the allergen list. */
  allergenInfoVerified: boolean;
}

export interface RestaurantDetail extends Restaurant {
  description: string;
  banner: string;
  address: string;
}

export interface RestaurantFilters {
  q?: string;
  cuisine?: string;
  sort?: "rating" | "eta" | "price" | "popular";
  vegOnly?: boolean;
  jainFriendly?: boolean;
  maxPrice?: number;
  openNow?: boolean;
}

export interface MenuCategory {
  id: string;
  name: string;
  dishes: Dish[];
}

export interface CartItem {
  id: string;
  dishId: string;
  restaurantId: string;
  restaurantName: string;
  name: string;
  image: string;
  price: number;
  quantity: number;
  isVeg: boolean;
  isJainFriendly: boolean;
  spiceLevel: SpiceLevel;
  allergens: Allergen[];
  dietaryVerified: boolean;
  allergenInfoVerified: boolean;
}

export interface CartTotals {
  subtotal: number;
  deliveryFee: number;
  taxes: number;
  discount: number;
  total: number;
}

export interface Cart {
  id: string;
  restaurantId: string | null;
  restaurantName: string | null;
  items: CartItem[];
  totals: CartTotals;
  totalQuantity: number;
}

export interface AddCartItemInput {
  dishId: string;
  quantity?: number;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface OrderItem {
  dishId: string;
  name: string;
  price: number;
  quantity: number;
  isVeg: boolean;
}

export interface OrderTimelineEntry {
  status: OrderStatus;
  at: string;
  note?: string;
}

export interface OrderTracking {
  restaurant: GeoPoint;
  destination: GeoPoint;
  /** Current delivery-partner position. Null before a partner is assigned. */
  courier: GeoPoint | null;
  courierUpdatedAt?: string;
  /** Road polyline from the restaurant to the address, when the backend provides it. */
  route?: GeoPoint[];
  /** True when courier positions and the route come from the demo simulator, not real GPS. */
  simulated?: boolean;
}

export interface Order {
  id: string;
  orderNumber: string;
  restaurantId: string;
  restaurantName: string;
  items: OrderItem[];
  totals: CartTotals;
  deliveryAddress: string;
  status: OrderStatus;
  /** Estimated minutes still remaining. */
  etaMinutes: number;
  /** Delivery estimate at the time the order was placed. */
  initialEtaMinutes?: number;
  placedAt: string;
  updatedAt: string;
  timeline: OrderTimelineEntry[];
  canCancel: boolean;
  tracking?: OrderTracking;
}

export interface OrderPreview extends CartTotals {
  items: OrderItem[];
  restaurantName: string | null;
  deliveryAddress: string;
  estimatedArrival: string;
  requiresExtraApproval: boolean;
  approvalThreshold: number;
  addressId?: string | null;
  confirmationId: string | null;
}

export interface CreateOrderInput {
  confirmationId: string;
  addressId?: string;
}

/* ---------- Genie ---------- */

export type ToolExecutionStatus = "running" | "success" | "error";

export interface ToolExecution {
  id: string;
  name: string;
  label: string;
  description: string;
  status: ToolExecutionStatus;
  durationMs?: number;
}

export interface Recommendation {
  dishId: string;
  name: string;
  image: string;
  restaurantId: string;
  restaurantName: string;
  price: number;
  spiceLevel: SpiceLevel;
  deliveryEtaMinutes: number;
  isVeg: boolean;
  isJainFriendly: boolean;
  allergens: Allergen[];
  dietaryVerified: boolean;
  allergenInfoVerified: boolean;
}

export interface OrderConfirmation {
  id: string;
  restaurantName: string;
  items: OrderItem[];
  totals: CartTotals;
  deliveryAddress: string;
  estimatedArrival: string;
  requiresExtraApproval: boolean;
  approvalThreshold: number;
  /** Order created from this confirmation, once the backend has accepted it. */
  placedOrderId?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  status?: "streaming" | "done" | "error";
  toolExecutions?: ToolExecution[];
  recommendations?: Recommendation[];
  confirmation?: OrderConfirmation | null;
}

export interface Conversation {
  id: string;
  /** Conversation ID assigned by the backend, when known. */
  remoteId?: string;
  title: string;
  updatedAt: string;
  messages: ChatMessage[];
}

/** Normalized SSE events from POST /api/genie/chat/stream */
export type GenieStreamEvent =
  | { type: "start"; conversationId: string; messageId: string }
  | { type: "token"; text: string }
  | { type: "tool_start"; id: string; name: string; label: string; description: string }
  | { type: "tool_end"; id: string; status: "success" | "error"; description?: string; durationMs?: number }
  | { type: "recommendations"; items: Recommendation[] }
  | { type: "confirmation"; confirmation: OrderConfirmation | null }
  | { type: "done"; conversationId?: string }
  | { type: "error"; message: string };

export interface GenieChatRequest {
  conversationId?: string;
  message: string;
}

export type ApiErrorShape = { message: string; status?: number; code?: string };
