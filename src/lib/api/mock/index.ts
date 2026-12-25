/**
 * DEVELOPMENT-ONLY mock adapter.
 * Implements the FastAPI contract in the browser so every screen works without
 * a backend. Enabled only when NEXT_PUBLIC_USE_MOCK=true and NODE_ENV!=="production".
 */
import type {
  Address,
  Allergen,
  Cart,
  DietaryPreference,
  GenieStreamEvent,
  MenuCategory,
  GeoPoint,
  Order,
  OrderConfirmation,
  OrderPreview,
  Recommendation,
  RestaurantDetail,
  ToolExecution,
  User,
} from "@/types";
import { APPROVAL_THRESHOLD } from "@/constants";
import { getMockDatabase, CATEGORY_ORDER, AREAS } from "./data";
import {
  advanceOrder,
  cartFingerprint,
  computeTotals,
  createConfirmation,
  createMockToken,
  dishToCartItem,
  findDish,
  getCart,
  getStore,
  nextId,
  recomputeCart,
  saveCart,
  userIdFromToken,
} from "./store";
import { runMockGenie } from "./genie";

const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));

const DEFAULT_DESTINATION: GeoPoint = { lat: 12.9784, lng: 77.6408 };

/** Best-effort geocode for the mock dataset: match a known Bengaluru area name. */
function geocodeAddress(address: Pick<Address, "line1" | "city">): GeoPoint {
  const text = `${address.line1} ${address.city}`.toLowerCase();
  const area = AREAS.find((a) => text.includes(a.name.toLowerCase()));
  if (area) return area.location;
  const hash = Array.from(`${address.line1}${address.city}`).reduce((n, ch) => n + ch.charCodeAt(0), 0);
  return {
    lat: DEFAULT_DESTINATION.lat + ((hash % 17) - 8) * 0.006,
    lng: DEFAULT_DESTINATION.lng + ((hash % 13) - 6) * 0.006,
  };
}

/**
 * Fetch a real road route between two points from the public OSRM demo server.
 * Falls back to a simple 3-point line when the routing service is unreachable.
 * In production the backend should return the route in the order payload.
 */
async function fetchRoute(from: GeoPoint, to: GeoPoint): Promise<GeoPoint[]> {
  try {
    const url = `https://router.project-osrm.org/route/v1/driving/${from.lng},${from.lat};${to.lng},${to.lat}?overview=full&geometries=geojson`;
    const res = await fetch(url);
    if (res.ok) {
      const data = await res.json();
      const coords = data?.routes?.[0]?.geometry?.coordinates;
      if (Array.isArray(coords) && coords.length > 1) {
        return coords.map((c: [number, number]) => ({ lat: Number(c[1]), lng: Number(c[0]) }));
      }
    }
  } catch {
    // routing unavailable, use the fallback below
  }
  return [
    from,
    { lat: (from.lat + to.lat) / 2 + 0.003, lng: (from.lng + to.lng) / 2 - 0.003 },
    to,
  ];
}

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function fail(message: string, status = 400, code?: string) {
  return json({ detail: message, code }, status);
}

function auth(init: RequestInit): User | null {
  const headers = new Headers(init.headers);
  const authHeader = headers.get("Authorization");
  const token = authHeader?.replace(/^Bearer\s+/i, "") ?? null;
  const userId = userIdFromToken(token);
  if (!userId) return null;
  return getStore().usersById.get(userId)?.user ?? null;
}

async function body<T = Record<string, unknown>>(init: RequestInit): Promise<T> {
  if (typeof init.body === "string") {
    try {
      return JSON.parse(init.body) as T;
    } catch {
      return {} as T;
    }
  }
  return (init.body ?? {}) as unknown as T;
}

function isEmail(v: unknown): v is string {
  return typeof v === "string" && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v);
}

function buildPreview(user: User, cart: Cart): OrderPreview | null {
  if (!cart.items.length) return null;
  const defaultAddress = user.addresses.find((a) => a.isDefault) ?? user.addresses[0];
  const confirmationId = createConfirmation(user.id, cart, defaultAddress?.id ?? null);
  const db = getMockDatabase();
  const restaurant = db.restaurants.find((r) => r.id === cart.restaurantId);
  const eta = restaurant?.deliveryEtaMinutes ?? 35;
  const address = user.addresses.find((a) => a.isDefault)?.line1 ?? user.address ?? "";
  return {
    ...cart.totals,
    items: cart.items.map((i) => ({
      dishId: i.dishId,
      name: i.name,
      price: i.price,
      quantity: i.quantity,
      isVeg: i.isVeg,
    })),
    restaurantName: cart.restaurantName,
    deliveryAddress: address,
    estimatedArrival: new Date(Date.now() + eta * 60000).toISOString(),
    requiresExtraApproval: cart.totals.total > APPROVAL_THRESHOLD,
    approvalThreshold: APPROVAL_THRESHOLD,
    addressId: defaultAddress?.id ?? null,
    confirmationId,
  };
}

function eventStream(
  run: (emit: (event: GenieStreamEvent) => Promise<void>, signal?: AbortSignal) => Promise<void>,
  signal?: AbortSignal,
) {
  const encoder = new TextEncoder();
  let closed = false;
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      const emit = async (event: GenieStreamEvent) => {
        if (closed || signal?.aborted) return;
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      };
      try {
        await run(emit, signal);
      } catch (err) {
        if (!signal?.aborted) {
          await emit({ type: "error", message: err instanceof Error ? err.message : "Stream failed" });
        }
      } finally {
        closed = true;
        try {
          controller.close();
        } catch {
          // already closed
        }
      }
    },
    cancel() {
      closed = true;
    },
  });
  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
    },
  });
}

async function handle(path: string, init: RequestInit): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const url = new URL(path, "http://mock.local");
  const pathname = url.pathname.replace(/\/+$/, "") || "/";
  const q = url.searchParams;

  /* ---------------- AUTH ---------------- */
  if (pathname === "/api/auth/signup" && method === "POST") {
    await delay(350);
    const b = await body<Record<string, unknown>>(init);
    const email = typeof b.email === "string" ? b.email.trim().toLowerCase() : "";
    const password = typeof b.password === "string" ? b.password : "";
    const fullName = typeof b.fullName === "string" ? b.fullName.trim() : "";
    if (!isEmail(email)) return fail("Enter a valid email address.", 422);
    if (password.length < 8) return fail("Password must be at least 8 characters.", 422);
    if (fullName.length < 2) return fail("Enter your full name.", 422);
    const store = getStore();
    if (store.usersByEmail.has(email)) return fail("An account with this email already exists.", 409);
    const id = nextId("u");
    const address: Address = {
      id: nextId("addr"),
      label: "Home",
      line1: typeof b.address === "string" ? b.address : "",
      city: typeof b.city === "string" ? b.city : "",
      isDefault: true,
    };
    const user: User = {
      id,
      fullName,
      email,
      phone: typeof b.phone === "string" ? b.phone : "",
      address: address.line1,
      city: address.city,
      dietaryPreference: (b.dietaryPreference as DietaryPreference) ?? "vegetarian",
      allergens: Array.isArray(b.allergens) ? (b.allergens as Allergen[]) : [],
      defaultBudget: typeof b.defaultBudget === "number" ? b.defaultBudget : 300,
      addresses: address.line1 ? [address] : [],
    };
    const stored = { user, password };
    store.usersByEmail.set(email, stored);
    store.usersById.set(id, stored);
    return json({ accessToken: createMockToken(id), user }, 201);
  }

  if (pathname === "/api/auth/login" && method === "POST") {
    await delay(350);
    const b = await body<{ email?: string; password?: string }>(init);
    const email = (b.email ?? "").trim().toLowerCase();
    const stored = getStore().usersByEmail.get(email);
    if (!stored || stored.password !== b.password) {
      return fail("Email or password is incorrect.", 401);
    }
    return json({ accessToken: createMockToken(stored.user.id), user: stored.user });
  }

  if (pathname === "/api/auth/forgot-password" && method === "POST") {
    await delay(400);
    const b = await body<{ email?: string }>(init);
    if (!isEmail(b.email)) return fail("Enter a valid email address.", 422);
    return json({
      message: "If an account exists for this email, a reset link is on its way.",
    });
  }

  if (pathname === "/api/auth/me" && method === "GET") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    return json(user);
  }

  if (pathname === "/api/auth/me" && method === "PATCH") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(300);
    const b = await body<Partial<User>>(init);
    const store = getStore();
    const stored = store.usersById.get(user.id)!;
    const next: User = {
      ...user,
      fullName: typeof b.fullName === "string" && b.fullName.trim() ? b.fullName.trim() : user.fullName,
      phone: typeof b.phone === "string" ? b.phone : user.phone,
      address: typeof b.address === "string" ? b.address : user.address,
      city: typeof b.city === "string" ? b.city : user.city,
      dietaryPreference: (b.dietaryPreference as DietaryPreference) ?? user.dietaryPreference,
      allergens: Array.isArray(b.allergens) ? (b.allergens as Allergen[]) : user.allergens,
      otherAllergen: typeof b.otherAllergen === "string" ? b.otherAllergen : user.otherAllergen,
      defaultBudget: typeof b.defaultBudget === "number" ? b.defaultBudget : user.defaultBudget,
      addresses: Array.isArray(b.addresses)
        ? (b.addresses as Address[]).map((a) =>
            a.lat == null || a.lng == null ? { ...a, ...geocodeAddress(a) } : a,
          )
        : user.addresses,
    };
    stored.user = next;
    store.usersByEmail.set(next.email, stored);
    return json(next);
  }

  /* ---------------- RESTAURANTS ---------------- */
  if (pathname === "/api/restaurants" && method === "GET") {
    await delay(250);
    const db = getMockDatabase();
    const search = (q.get("q") ?? "").toLowerCase().trim();
    const cuisine = q.get("cuisine");
    const sort = q.get("sort");
    const vegOnly = q.get("vegOnly") === "true";
    const jainFriendly = q.get("jainFriendly") === "true";
    const openNow = q.get("openNow") === "true";
    const maxPrice = q.get("maxPrice") ? Number(q.get("maxPrice")) : null;

    const minPriceByRestaurant = new Map<string, number>();
    if (maxPrice != null) {
      for (const d of db.dishes) {
        if (!d.isAvailable) continue;
        const cur = minPriceByRestaurant.get(d.restaurantId);
        if (cur == null || d.price < cur) minPriceByRestaurant.set(d.restaurantId, d.price);
      }
    }

    let list: RestaurantDetail[] = db.restaurants.filter((r) => {
      if (search && !`${r.name} ${r.cuisines.join(" ")} ${r.area}`.toLowerCase().includes(search)) return false;
      if (cuisine && !r.cuisines.includes(cuisine)) return false;
      if (vegOnly && !r.vegOnly) return false;
      if (jainFriendly && !r.jainFriendly) return false;
      if (openNow && !r.isOpen) return false;
      if (maxPrice != null && (minPriceByRestaurant.get(r.id) ?? Infinity) > maxPrice) return false;
      return true;
    });

    switch (sort) {
      case "rating":
        list = list.sort((a, b) => b.rating - a.rating);
        break;
      case "eta":
        list = list.sort((a, b) => a.deliveryEtaMinutes - b.deliveryEtaMinutes);
        break;
      case "price":
        list = list.sort((a, b) => a.priceForTwo - b.priceForTwo);
        break;
      default:
        list = list.sort((a, b) => b.rating * 100 + b.ratingCount / 100 - (a.rating * 100 + a.ratingCount / 100));
    }
    return json(list);
  }

  const restDetail = pathname.match(/^\/api\/restaurants\/([^/]+)$/);
  if (restDetail && method === "GET") {
    await delay(200);
    const r = getMockDatabase().restaurants.find((x) => x.id === restDetail[1]);
    if (!r) return fail("Restaurant not found.", 404);
    return json(r);
  }

  const restMenu = pathname.match(/^\/api\/restaurants\/([^/]+)\/menu$/);
  if (restMenu && method === "GET") {
    await delay(250);
    const db = getMockDatabase();
    const r = db.restaurants.find((x) => x.id === restMenu[1]);
    if (!r) return fail("Restaurant not found.", 404);
    const dishes = db.dishes.filter((d) => d.restaurantId === r.id);
    const groups = new Map<string, typeof dishes>();
    for (const d of dishes) {
      const arr = groups.get(d.category) ?? [];
      arr.push(d);
      groups.set(d.category, arr);
    }
    const order = (name: string) => {
      const idx = CATEGORY_ORDER.indexOf(name);
      return idx === -1 ? CATEGORY_ORDER.length : idx;
    };
    const categories: MenuCategory[] = Array.from(groups.entries())
      .sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0]))
      .map(([name, list]) => ({
        id: name.toLowerCase().replace(/\s+/g, "-"),
        name,
        dishes: list.sort((a, b) => b.rating - a.rating),
      }));
    return json(categories);
  }

  /* ---------------- CART ---------------- */
  if (pathname === "/api/cart" && method === "GET") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    const cart = recomputeCart(getCart(user.id));
    saveCart(user.id, cart);
    return json(cart);
  }

  if (pathname === "/api/cart/items" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(200);
    const b = await body<{ dishId?: string; quantity?: number }>(init);
    if (!b.dishId) return fail("dishId is required.", 422);
    const found = findDish(b.dishId);
    if (!found) return fail("Dish not found.", 404);
    if (!found.restaurant.isOpen) return fail("This restaurant is closed right now.", 409, "RESTAURANT_CLOSED");
    if (!found.dish.isAvailable) return fail("This dish is not available right now.", 409, "DISH_UNAVAILABLE");
    const qty = Math.min(10, Math.max(1, Math.floor(b.quantity ?? 1)));
    const cart = recomputeCart(getCart(user.id));
    if (cart.restaurantId && cart.restaurantId !== found.dish.restaurantId && cart.items.length) {
      return fail(
        `Your cart has items from ${cart.restaurantName}. Clear the cart to order from ${found.restaurant.name}.`,
        409,
        "CART_CONFLICT",
      );
    }
    const existing = cart.items.find((i) => i.dishId === found.dish.id);
    if (existing) existing.quantity = Math.min(10, existing.quantity + qty);
    else cart.items.push({ ...dishToCartItem(found.dish, found.restaurant.name), quantity: qty });
    cart.restaurantId = found.restaurant.id;
    cart.restaurantName = found.restaurant.name;
    const next = recomputeCart(cart);
    saveCart(user.id, next);
    return json(next, 201);
  }

  const cartItem = pathname.match(/^\/api\/cart\/items\/([^/]+)$/);
  if (cartItem && (method === "PATCH" || method === "DELETE")) {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(150);
    const cart = recomputeCart(getCart(user.id));
    const idx = cart.items.findIndex((i) => i.id === cartItem[1]);
    if (idx === -1) return fail("Cart item not found.", 404);
    if (method === "DELETE") {
      cart.items.splice(idx, 1);
    } else {
      const b = await body<{ quantity?: number }>(init);
      const qty = Math.floor(Number(b.quantity ?? cart.items[idx].quantity));
      if (!Number.isFinite(qty) || qty < 0 || qty > 10) return fail("Quantity must be between 1 and 10.", 422);
      if (qty === 0) cart.items.splice(idx, 1);
      else cart.items[idx].quantity = qty;
    }
    if (!cart.items.length) {
      cart.restaurantId = null;
      cart.restaurantName = null;
    }
    const next = recomputeCart(cart);
    saveCart(user.id, next);
    return json(next);
  }

  /* ---------------- ORDERS ---------------- */
  if (pathname === "/api/orders/preview" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(350);
    const cart = recomputeCart(getCart(user.id));
    if (!cart.items.length) return fail("Your cart is empty.", 400, "EMPTY_CART");
    const preview = buildPreview(user, cart);
    return json(preview);
  }

  if (pathname === "/api/orders/approve" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    const b = await body<{
      confirmationId?: string;
      approvedTotal?: number;
      extraApprovedTotal?: number;
      addressId?: string;
    }>(init);
    const store = getStore();
    const conf = b.confirmationId ? store.confirmations.get(b.confirmationId) : null;
    if (!conf || conf.userId !== user.id) {
      return fail("This confirmation is invalid or has expired. Please review your order again.", 409, "INVALID_CONFIRMATION");
    }
    if (Date.now() - conf.createdAt > 10 * 60 * 1000) {
      return fail("This confirmation has expired. Please review your order again.", 409, "EXPIRED_CONFIRMATION");
    }
    const cart = recomputeCart(getCart(user.id));
    if (cartFingerprint(cart.items) !== conf.fingerprint) {
      return fail("Your cart changed after the preview. Please review it again.", 409, "CART_CHANGED");
    }
    const currentAddressId = b.addressId ?? conf.addressId;
    if (currentAddressId !== conf.addressId) {
      return fail("Your delivery address changed after the preview. Please review it again.", 409, "ADDRESS_CHANGED");
    }
    if (b.approvedTotal !== cart.totals.total) {
      return fail("The approved total does not match the preview.", 409, "APPROVAL_TOTAL_MISMATCH");
    }
    const needsExtra = cart.totals.total > APPROVAL_THRESHOLD;
    if (needsExtra && b.extraApprovedTotal !== cart.totals.total) {
      return fail(`Orders above ₹${APPROVAL_THRESHOLD} need separate approval for the full total.`, 400, "EXTRA_APPROVAL_REQUIRED");
    }
    if (!needsExtra && b.extraApprovedTotal != null) {
      return fail("Extra charge approval is not required for this order.", 400, "UNEXPECTED_EXTRA_APPROVAL");
    }
    conf.approvedTotal = b.approvedTotal;
    conf.extraApproved = needsExtra;
    return json({ confirmationId: conf.id, approvedAt: new Date().toISOString(), total: conf.approvedTotal, extraChargeApproved: conf.extraApproved, status: "active" });
  }

  if (pathname === "/api/orders" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(500);
    const b = await body<{ confirmationId?: string; addressId?: string }>(init);
    if (!b.confirmationId) return fail("A confirmation ID is required to place an order.", 400, "MISSING_CONFIRMATION");
    const store = getStore();
    const conf = store.confirmations.get(b.confirmationId);
    if (!conf || conf.userId !== user.id) {
      return fail("This confirmation is invalid or has expired. Please review your order again.", 409, "INVALID_CONFIRMATION");
    }
    if (Date.now() - conf.createdAt > 10 * 60 * 1000) {
      store.confirmations.delete(b.confirmationId);
      return fail("This confirmation has expired. Please review your order again.", 409, "EXPIRED_CONFIRMATION");
    }
    const cart = recomputeCart(getCart(user.id));
    if (!cart.items.length) return fail("Your cart is empty.", 400, "EMPTY_CART");
    if (cartFingerprint(cart.items) !== conf.fingerprint) {
      return fail("Your cart changed after the preview. Please review it again.", 409, "CART_CHANGED");
    }
    if (conf.approvedTotal !== cart.totals.total) {
      return fail("Approve the final order preview before placing the order.", 409, "ORDER_APPROVAL_REQUIRED");
    }
    const currentAddressId = b.addressId ?? user.addresses.find((a) => a.isDefault)?.id ?? user.addresses[0]?.id ?? null;
    if (currentAddressId !== conf.addressId) {
      return fail("Your delivery address changed after the preview. Please review it again.", 409, "ADDRESS_CHANGED");
    }
    const restaurant = getMockDatabase().restaurants.find((r) => r.id === cart.restaurantId);
    if (!restaurant || !restaurant.isOpen) return fail("This restaurant is closed right now.", 409, "RESTAURANT_CLOSED");
    if (cart.totals.total > APPROVAL_THRESHOLD && !conf.extraApproved) {
      return fail(`Orders above ₹${APPROVAL_THRESHOLD} need extra approval.`, 400, "EXTRA_APPROVAL_REQUIRED");
    }

    // single-use: consume confirmation to prevent duplicate submissions
    store.confirmations.delete(b.confirmationId);

    const now = Date.now();
    const address =
      user.addresses.find((a) => a.id === b.addressId) ??
      user.addresses.find((a) => a.isDefault) ??
      user.addresses[0];
    const origin: GeoPoint = restaurant.location ?? DEFAULT_DESTINATION;
    const destination: GeoPoint =
      address?.lat != null && address?.lng != null
        ? { lat: address.lat, lng: address.lng }
        : geocodeAddress({ line1: user.address, city: user.city });
    const route = await fetchRoute(origin, destination);

    const order: Order = {
      id: nextId("ord"),
      orderNumber: `TWG${String(100000 + Math.floor(Math.random() * 899999))}`,
      restaurantId: restaurant.id,
      restaurantName: restaurant.name,
      items: conf.items,
      totals: cart.totals,
      deliveryAddress: address ? `${address.line1}, ${address.city}` : `${user.address}, ${user.city}`,
      status: "PLACED",
      etaMinutes: restaurant.deliveryEtaMinutes,
      initialEtaMinutes: restaurant.deliveryEtaMinutes,
      placedAt: new Date(now).toISOString(),
      updatedAt: new Date(now).toISOString(),
      timeline: [{ status: "PLACED", at: new Date(now).toISOString() }],
      canCancel: true,
      tracking: {
        restaurant: origin,
        destination,
        courier: origin,
        courierUpdatedAt: new Date(now).toISOString(),
        route,
      },
    };
    const list = store.orders.get(user.id) ?? [];
    list.unshift(order);
    store.orders.set(user.id, list);
    saveCart(user.id, recomputeCart({ ...cart, items: [], restaurantId: null, restaurantName: null }));
    return json(order, 201);
  }

  if (pathname === "/api/orders" && method === "GET") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(250);
    const list = (getStore().orders.get(user.id) ?? []).map(advanceOrder);
    getStore().orders.set(user.id, list);
    return json(list);
  }

  const orderCancel = pathname.match(/^\/api\/orders\/([^/]+)\/cancel$/);
  if (orderCancel && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(350);
    const list = (getStore().orders.get(user.id) ?? []).map(advanceOrder);
    const order = list.find((o) => o.id === orderCancel[1]);
    if (!order) return fail("Order not found.", 404);
    if (!order.canCancel) return fail("This order can no longer be cancelled.", 409, "NOT_CANCELLABLE");
    const now = new Date().toISOString();
    order.status = "CANCELLED";
    order.canCancel = false;
    order.updatedAt = now;
    order.timeline.push({ status: "CANCELLED", at: now });
    getStore().orders.set(user.id, list);
    return json(order);
  }

  const orderDetail = pathname.match(/^\/api\/orders\/([^/]+)$/);
  if (orderDetail && method === "GET") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    await delay(200);
    const list = (getStore().orders.get(user.id) ?? []).map(advanceOrder);
    getStore().orders.set(user.id, list);
    const order = list.find((o) => o.id === orderDetail[1]);
    if (!order) return fail("Order not found.", 404);
    return json(order);
  }

  /* ---------------- GENIE ---------------- */
  if (pathname === "/api/genie/chat" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    const b = await body<{ conversationId?: string; message?: string }>(init);
    if (!b.message?.trim()) return fail("Message cannot be empty.", 422);
    let conversationId = b.conversationId;
    let messageId = "";
    let content = "";
    const toolExecutions: ToolExecution[] = [];
    let recommendations: Recommendation[] = [];
    let confirmation: OrderConfirmation | null = null;
    await runMockGenie(user.id, user, conversationId, b.message, async (ev) => {
      await delay(10);
      if (ev.type === "start") {
        conversationId = ev.conversationId;
        messageId = ev.messageId;
      } else if (ev.type === "token") content += ev.text;
      else if (ev.type === "tool_start") toolExecutions.push({ id: ev.id, name: ev.name, label: ev.label, description: ev.description, status: "running" });
      else if (ev.type === "tool_end") {
        const t = toolExecutions.find((x) => x.id === ev.id);
        if (t) Object.assign(t, { status: ev.status, description: ev.description ?? t.description, durationMs: ev.durationMs });
      } else if (ev.type === "recommendations") recommendations = ev.items;
      else if (ev.type === "confirmation") confirmation = ev.confirmation;
    });
    return json({ conversationId, messageId, content, toolExecutions, recommendations, confirmation });
  }

  if (pathname === "/api/genie/chat/stream" && method === "POST") {
    const user = auth(init);
    if (!user) return fail("Session expired. Please sign in again.", 401);
    const b = await body<{ conversationId?: string; message?: string }>(init);
    if (!b.message?.trim()) return fail("Message cannot be empty.", 422);
    return eventStream(
      (emit, signal) => runMockGenie(user.id, user, b.conversationId, b.message!, emit, signal),
      init.signal ?? undefined,
    );
  }

  return fail(`Mock adapter has no handler for ${method} ${pathname}`, 404);
}

export async function mockFetch(path: string, init: RequestInit): Promise<Response> {
  try {
    return await handle(path, init);
  } catch (err) {
    console.error("[mock adapter]", err);
    return fail("Unexpected mock adapter error.", 500);
  }
}
