/**
 * DEVELOPMENT-ONLY in-memory mock state.
 * Mirrors the FastAPI contract closely enough to exercise every UI flow.
 */
import type {
  Address,
  Allergen,
  Cart,
  CartItem,
  Conversation,
  DietaryPreference,
  Dish,
  GeoPoint,
  Order,
  OrderItem,
  OrderStatus,
  RestaurantDetail,
  User,
} from "@/types";
import { APPROVAL_THRESHOLD } from "@/constants";
import { getMockDatabase } from "./data";

interface StoredUser {
  user: User;
  password: string;
}

interface ConfirmationRecord {
  id: string;
  userId: string;
  fingerprint: string;
  addressId: string | null;
  items: OrderItem[];
  createdAt: number;
  approvedTotal: number | null;
  extraApproved: boolean;
}

export interface MockStore {
  usersByEmail: Map<string, StoredUser>;
  usersById: Map<string, StoredUser>;
  carts: Map<string, Cart>;
  orders: Map<string, Order[]>;
  conversations: Map<string, Conversation[]>;
  confirmations: Map<string, ConfirmationRecord>;
  counter: number;
}

declare global {
  // eslint-disable-next-line no-var
  var __twiggyMockStore: MockStore | undefined;
}

function seedUser(): StoredUser {
  const address: Address = {
    id: "addr_home",
    label: "Home",
    line1: "42, 2nd Cross, Indiranagar",
    city: "Bengaluru",
    pincode: "560038",
    isDefault: true,
    lat: 12.9784,
    lng: 77.6408,
  };
  return {
    password: "demo1234",
    user: {
      id: "u_demo",
      fullName: "Demo User",
      email: "demo@twiggy.app",
      phone: "9876543210",
      address: address.line1,
      city: address.city,
      dietaryPreference: "vegetarian",
      allergens: ["peanuts"],
      defaultBudget: 350,
      addresses: [address],
    },
  };
}

export function getStore(): MockStore {
  if (typeof globalThis !== "undefined" && globalThis.__twiggyMockStore) {
    return globalThis.__twiggyMockStore;
  }
  const seeder = seedUser();
  const store: MockStore = {
    usersByEmail: new Map([[seeder.user.email, seeder]]),
    usersById: new Map([[seeder.user.id, seeder]]),
    carts: new Map(),
    orders: new Map(),
    conversations: new Map(),
    confirmations: new Map(),
    counter: 1000,
  };
  if (typeof globalThis !== "undefined") globalThis.__twiggyMockStore = store;
  return store;
}

export function nextId(prefix: string) {
  const s = getStore();
  s.counter += 1;
  return `${prefix}_${s.counter.toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/* ---------- tokens ---------- */

export function createMockToken(userId: string) {
  const header = btoa(JSON.stringify({ alg: "none", typ: "JWT" }));
  const payload = btoa(
    JSON.stringify({ sub: userId, exp: Math.floor(Date.now() / 1000) + 60 * 60 * 24 }),
  );
  return `${header}.${payload}.mock`;
}

export function userIdFromToken(token: string | null): string | null {
  if (!token) return null;
  try {
    const payload = JSON.parse(atob(token.split(".")[1] ?? ""));
    if (typeof payload.exp === "number" && payload.exp * 1000 <= Date.now()) return null;
    const stored = getStore().usersById.get(payload.sub);
    return stored ? stored.user.id : null;
  } catch {
    return null;
  }
}

/* ---------- cart maths ---------- */

export function emptyCart(userId: string): Cart {
  return {
    id: `cart_${userId}`,
    restaurantId: null,
    restaurantName: null,
    items: [],
    totals: { subtotal: 0, deliveryFee: 0, taxes: 0, discount: 0, total: 0 },
    totalQuantity: 0,
  };
}

export function computeTotals(items: CartItem[], deliveryFee: number): Cart["totals"] {
  const subtotal = items.reduce((sum, i) => sum + i.price * i.quantity, 0);
  const fee = items.length ? deliveryFee : 0;
  const taxes = Math.round(subtotal * 0.05);
  const discount = subtotal >= 600 ? Math.min(100, Math.round(subtotal * 0.1)) : 0;
  const total = subtotal + fee + taxes - discount;
  return { subtotal, deliveryFee: fee, taxes, discount, total };
}

export function getCart(userId: string): Cart {
  const s = getStore();
  return s.carts.get(userId) ?? emptyCart(userId);
}

export function saveCart(userId: string, cart: Cart) {
  getStore().carts.set(userId, cart);
}

export function recomputeCart(cart: Cart): Cart {
  const restaurant = cart.restaurantId
    ? getMockDatabase().restaurants.find((r) => r.id === cart.restaurantId)
    : undefined;
  const totals = computeTotals(cart.items, restaurant?.deliveryFee ?? 0);
  return {
    ...cart,
    totals,
    totalQuantity: cart.items.reduce((n, i) => n + i.quantity, 0),
  };
}

export function cartFingerprint(items: CartItem[]) {
  return items
    .map((i) => `${i.dishId}:${i.quantity}:${i.price}`)
    .sort()
    .join("|");
}

/* ---------- orders ---------- */

export function createConfirmation(userId: string, cart: Cart, addressId: string | null = null): string | null {
  if (!cart.items.length) return null;
  const id = nextId("conf");
  getStore().confirmations.set(id, {
    id,
    userId,
    fingerprint: cartFingerprint(cart.items),
    addressId,
    items: cart.items.map((i) => ({
      dishId: i.dishId,
      name: i.name,
      price: i.price,
      quantity: i.quantity,
      isVeg: i.isVeg,
    })),
    createdAt: Date.now(),
    approvedTotal: null,
    extraApproved: false,
  });
  return id;
}

/**
 * Mock-only speed-up: one real second counts as MOCK_TIME_SCALE order-seconds so
 * the full delivery lifecycle can be reviewed in a few minutes.
 */
const MOCK_TIME_SCALE = 12;

const FLOW: OrderStatus[] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const ORDER_ETA_STEPS: Record<OrderStatus, number> = {
  PLACED: 0,
  ACCEPTED: 15,
  PREPARING: 30,
  OUT_FOR_DELIVERY: 55,
  DELIVERED: 100,
  CANCELLED: 0,
};

function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

/** Position along a polyline at fraction t (0..1) of its total length. */
export function pointAlongRoute(route: GeoPoint[], t: number): GeoPoint {
  if (route.length === 0) return { lat: 0, lng: 0 };
  if (route.length === 1) return route[0];
  const clamped = Math.min(1, Math.max(0, t));
  const lengths: number[] = [];
  let total = 0;
  for (let i = 1; i < route.length; i++) {
    const dx = route[i].lng - route[i - 1].lng;
    const dy = route[i].lat - route[i - 1].lat;
    const d = Math.sqrt(dx * dx + dy * dy);
    lengths.push(d);
    total += d;
  }
  if (total === 0) return route[0];
  let target = clamped * total;
  for (let i = 0; i < lengths.length; i++) {
    if (target <= lengths[i] || i === lengths.length - 1) {
      const segT = lengths[i] === 0 ? 0 : target / lengths[i];
      const a = route[i];
      const b = route[i + 1];
      return { lat: lerp(a.lat, b.lat, segT), lng: lerp(a.lng, b.lng, segT) };
    }
    target -= lengths[i];
  }
  return route[route.length - 1];
}

function courierForProgress(order: Order, progress: number): GeoPoint | null {
  const tracking = order.tracking;
  if (!tracking) return null;
  if (progress >= ORDER_ETA_STEPS.DELIVERED) return tracking.destination;
  if (progress < ORDER_ETA_STEPS.OUT_FOR_DELIVERY) return tracking.restaurant;
  const routed = tracking.route && tracking.route.length > 1;
  const t = (progress - ORDER_ETA_STEPS.OUT_FOR_DELIVERY) / (100 - ORDER_ETA_STEPS.OUT_FOR_DELIVERY);
  if (routed) return pointAlongRoute(tracking.route!, t);
  return {
    lat: lerp(tracking.restaurant.lat, tracking.destination.lat, t),
    lng: lerp(tracking.restaurant.lng, tracking.destination.lng, t),
  };
}

/** Advance order status and courier position over time so tracking is live in mock mode. */
export function advanceOrder(order: Order): Order {
  if (order.status === "DELIVERED" || order.status === "CANCELLED") return order;
  const elapsedMinutes = ((Date.now() - new Date(order.placedAt).getTime()) / 60000) * MOCK_TIME_SCALE;
  const total = (order.initialEtaMinutes ?? order.etaMinutes) + 20;
  const progress = Math.min(100, Math.max(0, (elapsedMinutes / total) * 100));
  let next: OrderStatus = "PLACED";
  for (const status of FLOW) {
    if (progress >= ORDER_ETA_STEPS[status]) next = status;
  }
  const now = new Date().toISOString();
  const flowIndex = FLOW.indexOf(next);
  const prevIndex = FLOW.indexOf(order.status);
  const timeline = [...order.timeline];
  for (const status of FLOW.slice(prevIndex + 1, flowIndex + 1)) {
    timeline.push({ status, at: now });
  }
  const remainingOrderMinutes = Math.max(0, Math.round(total * (1 - progress / 100)));
  let tracking = order.tracking;
  if (tracking) {
    const courier = courierForProgress(order, progress);
    const moved =
      !!courier &&
      (!tracking.courier ||
        Math.abs(tracking.courier.lat - courier.lat) > 0.00005 ||
        Math.abs(tracking.courier.lng - courier.lng) > 0.00005);
    tracking = {
      ...tracking,
      courier,
      courierUpdatedAt: moved || next !== order.status ? now : tracking.courierUpdatedAt,
    };
  }
  return {
    ...order,
    status: next,
    etaMinutes: next === "DELIVERED" ? 0 : Math.max(1, remainingOrderMinutes),
    updatedAt: now,
    timeline,
    canCancel: next === "PLACED" || next === "ACCEPTED",
    tracking,
  };
}

/* ---------- helpers ---------- */

export function dishToCartItem(dish: Dish, restaurantName: string): CartItem {
  return {
    id: nextId("ci"),
    dishId: dish.id,
    restaurantId: dish.restaurantId,
    restaurantName,
    name: dish.name,
    image: dish.image,
    price: dish.price,
    quantity: 1,
    isVeg: dish.isVeg,
    isJainFriendly: dish.isJainFriendly,
    spiceLevel: dish.spiceLevel,
    allergens: dish.allergens,
    dietaryVerified: dish.dietaryVerified,
    allergenInfoVerified: dish.allergenInfoVerified,
  };
}

export function findDish(dishId: string): { dish: Dish; restaurant: RestaurantDetail } | null {
  const db = getMockDatabase();
  const dish = db.dishes.find((d) => d.id === dishId);
  if (!dish) return null;
  const restaurant = db.restaurants.find((r) => r.id === dish.restaurantId);
  if (!restaurant) return null;
  return { dish, restaurant };
}

export { APPROVAL_THRESHOLD };
export type { DietaryPreference, Allergen };
