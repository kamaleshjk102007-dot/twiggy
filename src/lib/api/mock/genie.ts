/**
 * DEVELOPMENT-ONLY mock Genie.
 * A small rule-based stand-in for the backend AI orchestrator. The real
 * orchestration (LLM + MCP tools) lives in the FastAPI backend.
 */
import type {
  Cart,
  CartItem,
  Conversation,
  Dish,
  GenieStreamEvent,
  OrderConfirmation,
  Recommendation,
  SpiceLevel,
  ToolExecution,
  User,
} from "@/types";
import { APPROVAL_THRESHOLD, SPICE_LABELS } from "@/constants";
import { getMockDatabase } from "./data";
import {
  advanceOrder,
  createConfirmation,
  dishToCartItem,
  findDish,
  getCart,
  getStore,
  nextId,
  recomputeCart,
  saveCart,
} from "./store";

/* ---------- parsing ---------- */

function parseBudget(text: string): number | null {
  const m = text.match(/(?:under|below|less than|within|max|upto|up to|budget(?: is| of)?)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})/i);
  if (m) return Number(m[1]);
  const m2 = text.match(/(?:₹|rs\.?|inr)\s*(\d{2,5})/i);
  if (m2) return Number(m2[1]);
  return null;
}

function parseEta(text: string): number | null {
  const m = text.match(/(?:in|within|under|less than|max)\s*(\d{2,3})\s*min/i);
  return m ? Number(m[1]) : null;
}

function parseAllergens(text: string): string[] {
  const out: string[] = [];
  const checks: [RegExp, string][] = [
    [/peanut|groundnut/i, "peanuts"],
    [/dairy|milk|paneer|cheese/i, "dairy"],
    [/gluten|wheat/i, "gluten"],
    [/soy|soya/i, "soy"],
    [/shellfish|shrimp|prawn/i, "shellfish"],
  ];
  for (const [re, name] of checks) {
    if (new RegExp(`(?:no|without|free of|allergic to|allergy to|avoid)[^.,;]{0,20}${re.source}`, "i").test(text)) {
      out.push(name);
    }
  }
  return out;
}

/* ---------- selection ---------- */

function toRecommendation(dish: Dish, restaurantName: string, eta: number): Recommendation {
  return {
    dishId: dish.id,
    name: dish.name,
    image: dish.image,
    restaurantId: dish.restaurantId,
    restaurantName,
    price: dish.price,
    spiceLevel: dish.spiceLevel,
    deliveryEtaMinutes: eta,
    isVeg: dish.isVeg,
    isJainFriendly: dish.isJainFriendly,
    allergens: dish.allergens,
    dietaryVerified: dish.dietaryVerified,
    allergenInfoVerified: dish.allergenInfoVerified,
  };
}

interface Filters {
  budget: number | null;
  maxEta: number | null;
  vegOnly: boolean;
  jain: boolean;
  allergens: string[];
  spicy: boolean;
  mild: boolean;
  healthy: boolean;
  highProtein: boolean;
  categoryHint: string | null;
  nameHint: string | null;
}

const NAME_HINTS = [
  "paneer",
  "biryani",
  "pizza",
  "burger",
  "dosa",
  "idli",
  "noodle",
  "pasta",
  "soup",
  "roll",
  "tikka",
  "curry",
  "salad",
  "sandwich",
  "wrap",
  "rice",
  "momos",
  "kebab",
  "naan",
  "waffle",
  "cake",
  "coffee",
  "shake",
];

function pickDishes(filters: Filters) {
  const db = getMockDatabase();
  const restById = new Map(db.restaurants.map((r) => [r.id, r]));

  const candidates: { dish: Dish; eta: number; rating: number }[] = [];
  for (const dish of db.dishes) {
    const rest = restById.get(dish.restaurantId);
    if (!rest || !rest.isOpen || !dish.isAvailable) continue;
    if (filters.budget != null && dish.price > filters.budget) continue;
    if (filters.maxEta != null && rest.deliveryEtaMinutes > filters.maxEta) continue;
    if (filters.vegOnly && !dish.isVeg) continue;
    if (filters.jain && !dish.isJainFriendly) continue;
    if (filters.allergens.length) {
      // Never assume a dish is safe when the backend has not verified its allergen data.
      if (!dish.allergenInfoVerified) continue;
      if (dish.allergens.some((a) => filters.allergens.includes(a))) continue;
    }
    if ((filters.vegOnly || filters.jain) && !dish.dietaryVerified) continue;
    if (filters.spicy && dish.spiceLevel < 2) continue;
    if (filters.mild && dish.spiceLevel > 1) continue;
    if (filters.healthy) {
      const ok = /salad|bowl|grill|sprout|oats|quinoa|juice|soup|paneer protein|tofu/i.test(dish.name + dish.description);
      if (!ok) continue;
    }
    if (filters.highProtein) {
      const ok = /paneer|chicken|protein|tofu|fish|egg|sprout|quinoa|dal|lentil/i.test(dish.name + dish.description);
      if (!ok) continue;
    }
    if (filters.categoryHint && dish.category.toLowerCase() !== filters.categoryHint) continue;
    if (filters.nameHint && !dish.name.toLowerCase().includes(filters.nameHint)) continue;
    candidates.push({ dish, eta: rest.deliveryEtaMinutes, rating: dish.rating + rest.rating * 0.3 - dish.price / 1000 });
  }
  candidates.sort((a, b) => b.rating - a.rating);

  // Spread picks across different restaurants
  const picked: { dish: Dish; eta: number }[] = [];
  const usedRestaurants = new Set<string>();
  for (const c of candidates) {
    if (picked.length >= 3) break;
    if (usedRestaurants.has(c.dish.restaurantId)) continue;
    usedRestaurants.add(c.dish.restaurantId);
    picked.push({ dish: c.dish, eta: c.eta });
  }
  for (const c of candidates) {
    if (picked.length >= 3) break;
    if (picked.some((p) => p.dish.id === c.dish.id)) continue;
    picked.push({ dish: c.dish, eta: c.eta });
  }
  return { results: picked, totalRestaurants: new Set(candidates.map((c) => c.dish.restaurantId)).size, totalDishes: candidates.length };
}

/* ---------- confirmation ---------- */

function buildConfirmation(user: User, cart: Cart): OrderConfirmation | null {
  if (!cart.items.length) return null;
  const defaultAddress = user.addresses.find((a) => a.isDefault) ?? user.addresses[0];
  const confId = createConfirmation(user.id, cart, defaultAddress?.id ?? null);
  if (!confId) return null;
  const address =
    user.addresses.find((a) => a.isDefault)?.line1 ?? user.address ?? "Your saved address";
  const db = getMockDatabase();
  const restaurant = db.restaurants.find((r) => r.id === cart.restaurantId);
  const eta = restaurant?.deliveryEtaMinutes ?? 35;
  return {
    id: confId,
    restaurantName: cart.restaurantName ?? "Restaurant",
    items: cart.items.map((i) => ({
      dishId: i.dishId,
      name: i.name,
      price: i.price,
      quantity: i.quantity,
      isVeg: i.isVeg,
    })),
    totals: cart.totals,
    deliveryAddress: address,
    estimatedArrival: new Date(Date.now() + eta * 60000).toISOString(),
    requiresExtraApproval: cart.totals.total > APPROVAL_THRESHOLD,
    approvalThreshold: APPROVAL_THRESHOLD,
  };
}

/* ---------- streaming ---------- */

type Emit = (event: GenieStreamEvent) => Promise<void>;

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function runTool(
  emit: Emit,
  tools: ToolExecution[],
  name: string,
  label: string,
  description: string,
  work: () => Promise<{ status: "success" | "error"; description?: string }>,
) {
  const id = nextId("tool");
  const started = Date.now();
  tools.push({ id, name, label, description, status: "running" });
  await emit({ type: "tool_start", id, name, label, description });
  await wait(380 + Math.random() * 320);
  const result = await work();
  const durationMs = Date.now() - started;
  const finalDesc = result.description ?? description;
  const entry = tools.find((t) => t.id === id)!;
  entry.status = result.status;
  entry.description = finalDesc;
  entry.durationMs = durationMs;
  await emit({ type: "tool_end", id, status: result.status, description: finalDesc, durationMs });
}

async function streamText(emit: Emit, text: string) {
  const chunks = text.match(/.{1,18}(\s|$)/g) ?? [text];
  for (const chunk of chunks) {
    await emit({ type: "token", text: chunk });
    await wait(18);
  }
}

function updateMessage(conv: Conversation, messageId: string, patch: Partial<Conversation["messages"][number]>) {
  const msg = conv.messages.find((m) => m.id === messageId);
  if (msg) Object.assign(msg, patch);
}

export async function runMockGenie(
  userId: string,
  user: User,
  conversationId: string | undefined,
  message: string,
  emit: Emit,
  signal?: AbortSignal,
) {
  const store = getStore();
  const list = store.conversations.get(userId) ?? [];
  store.conversations.set(userId, list);

  let conv = conversationId ? list.find((c) => c.id === conversationId) : undefined;
  if (!conv) {
    conv = { id: nextId("conv"), title: message.slice(0, 42), updatedAt: new Date().toISOString(), messages: [] };
    list.unshift(conv);
  }
  conv.updatedAt = new Date().toISOString();

  const userMsgId = nextId("msg");
  conv.messages.push({ id: userMsgId, role: "user", content: message, createdAt: new Date().toISOString() });
  const assistantId = nextId("msg");
  conv.messages.push({
    id: assistantId,
    role: "assistant",
    content: "",
    createdAt: new Date().toISOString(),
    status: "streaming",
    toolExecutions: [],
    recommendations: [],
    confirmation: null,
  });

  await emit({ type: "start", conversationId: conv.id, messageId: assistantId });

  const tools: ToolExecution[] = [];
  const text = message.trim().toLowerCase();
  const db = getMockDatabase();
  const restName = (id: string | null) => db.restaurants.find((r) => r.id === id)?.name ?? "the restaurant";

  try {
    if (signal?.aborted) return;

    /* ---- track order ---- */
    if (/\b(track|where('s| is) my order|order status|my order)\b/.test(text)) {
      let latestOrder: ReturnType<typeof advanceOrder> | null = null;
      await runTool(emit, tools, "get_orders", "Fetching orders", "Looking up your latest order…", async () => {
        const orders = (store.orders.get(userId) ?? []).map(advanceOrder);
        store.orders.set(userId, orders);
        latestOrder = orders[0] ?? null;
        return {
          status: "success",
          description: latestOrder ? `Found order #${latestOrder.orderNumber}.` : "No orders found yet.",
        };
      });
      const reply = latestOrder
        ? `Your order #${(latestOrder as { orderNumber: string }).orderNumber} from ${(latestOrder as { restaurantName: string }).restaurantName} is ${(latestOrder as { status: string }).status.replace(/_/g, " ").toLowerCase()}${(latestOrder as { etaMinutes: number }).etaMinutes ? ` and should arrive in about ${(latestOrder as { etaMinutes: number }).etaMinutes} minutes` : ""}. Open Order tracking for the full timeline.`
        : "You don't have any orders yet. Tell me what you're craving and I'll find something.";
      updateMessage(conv, assistantId, { content: reply, status: "done" });
      await streamText(emit, reply);
      await emit({ type: "done", conversationId: conv.id });
      return;
    }

    const cart = getCart(userId);

    /* ---- show cart ---- */
    if (/\b(show|view|see|what('s| is) in)\b.*\bcart\b|\bcart\b.*\bsummary\b/.test(text)) {
      let summary = "Your cart is empty. Tell me what you're craving.";
      await runTool(emit, tools, "get_cart", "Reading cart", "Fetching your current cart…", async () => {
        const c = recomputeCart(getCart(userId));
        saveCart(userId, c);
        summary = c.items.length
          ? `Your cart from ${c.restaurantName}: ${c.items.map((i) => `${i.quantity} × ${i.name} (₹${i.price * i.quantity})`).join(", ")}. Total is ₹${c.totals.total} including delivery and taxes.`
          : "Your cart is empty. Tell me what you're craving.";
        return { status: "success", description: c.items.length ? `${c.totalQuantity} item(s) in cart.` : "Cart is empty." };
      });
      const confirmation = buildConfirmation(user, recomputeCart(getCart(userId)));
      if (confirmation) {
        updateMessage(conv, assistantId, { confirmation });
        await emit({ type: "confirmation", confirmation });
      }
      updateMessage(conv, assistantId, { content: summary, status: "done" });
      await streamText(emit, summary);
      await emit({ type: "done", conversationId: conv.id });
      return;
    }

    /* ---- "make it two" ---- */
    const twoMatch = text.match(/\bmake (?:it|that|them) (two|three|\d+)\b|\bone more\b/);
    if (twoMatch && cart.items.length) {
      const targetIndexMatch = text.match(/\b(first|second|third|last)\b/);
      const ordinals: Record<string, number> = { first: 0, second: 1, third: 2, last: cart.items.length - 1 };
      const idx = targetIndexMatch ? ordinals[targetIndexMatch[1]] ?? cart.items.length - 1 : cart.items.length - 1;
      const qty = twoMatch[1] ? Number(twoMatch[1] === "two" ? 2 : twoMatch[1] === "three" ? 3 : twoMatch[1]) : Math.min(10, (cart.items[idx]?.quantity ?? 1) + 1);
      let reply = "";
      await runTool(emit, tools, "update_cart", "Updating cart", "Updating item quantity…", async () => {
        const c = recomputeCart(getCart(userId));
        const item = c.items[idx];
        if (!item) return { status: "error", description: "Item not found in cart." };
        item.quantity = Math.min(10, Math.max(1, qty));
        saveCart(userId, c);
        reply = `Updated: ${item.quantity} × ${item.name}. New total is ₹${c.totals.total}.`;
        return { status: "success", description: `Set ${item.name} to quantity ${item.quantity}.` };
      });
      const confirmation = buildConfirmation(user, recomputeCart(getCart(userId)));
      updateMessage(conv, assistantId, { confirmation, content: reply, status: "done" });
      await emit({ type: "confirmation", confirmation });
      await streamText(emit, reply);
      await emit({ type: "done", conversationId: conv.id });
      return;
    }

    /* ---- remove nth item ---- */
    const ordinalMatch = text.match(/\b(?:remove|delete|drop)\b.*?\b(first|second|third|fourth|last)\b/);
    const numberedRemove = text.match(/\b(?:remove|delete|drop)\b.*?(?:item\s*)?(\d)\b/);
    if ((ordinalMatch || numberedRemove) && cart.items.length) {
      const ordinals: Record<string, number> = { first: 0, second: 1, third: 2, fourth: 3, last: cart.items.length - 1 };
      const idx = ordinalMatch ? ordinals[ordinalMatch[1]] : Number(numberedRemove![1]) - 1;
      let reply = "";
      await runTool(emit, tools, "update_cart", "Updating cart", "Removing the item from your cart…", async () => {
        const c = recomputeCart(getCart(userId));
        const item = c.items[idx];
        if (!item) return { status: "error", description: "That item is not in your cart." };
        c.items.splice(idx, 1);
        if (!c.items.length) {
          c.restaurantId = null;
          c.restaurantName = null;
        }
        saveCart(userId, recomputeCart(c));
        reply = c.items.length
          ? `Removed ${item.name}. New total is ₹${recomputeCart(c).totals.total}.`
          : `Removed ${item.name}. Your cart is now empty.`;
        return { status: "success", description: `Removed ${item.name}.` };
      });
      const confirmation = buildConfirmation(user, recomputeCart(getCart(userId)));
      updateMessage(conv, assistantId, { confirmation, content: reply, status: "done" });
      await emit({ type: "confirmation", confirmation });
      await streamText(emit, reply);
      await emit({ type: "done", conversationId: conv.id });
      return;
    }

    /* ---- replace X with something less spicy ---- */
    const replaceMatch = message.match(/\breplace\s+(.+?)\s+with\s+(.+)/i);
    if (replaceMatch && cart.items.length) {
      const needle = replaceMatch[1].replace(/[.?!]/g, "").trim().toLowerCase();
      const lessSpicy = /less spicy|milder|mild/i.test(replaceMatch[2]);
      const cheaperWish = /cheaper|budget|less expensive/i.test(replaceMatch[2]);
      let reply = "";
      await runTool(emit, tools, "update_cart", "Updating cart", `Finding a replacement for “${replaceMatch[1]}”…`, async () => {
        const c = recomputeCart(getCart(userId));
        const index = c.items.findIndex((i) => i.name.toLowerCase().includes(needle) || needle.includes(i.name.toLowerCase()));
        if (index === -1) return { status: "error", description: "I could not find that item in your cart." };
        const current = c.items[index];
        const options = db.dishes.filter((d) => {
          if (d.restaurantId !== current.restaurantId || d.id === current.dishId || !d.isAvailable) return false;
          if (current.isVeg && !d.isVeg) return false;
          if (user.dietaryPreference === "jain" && !d.isJainFriendly) return false;
          if (user.allergens.length) {
            if (!d.allergenInfoVerified) return false;
            if (d.allergens.some((a) => user.allergens.includes(a))) return false;
          }
          if (lessSpicy && d.spiceLevel >= current.spiceLevel) return false;
          if (cheaperWish && d.price >= current.price) return false;
          const curRest = db.restaurants.find((r) => r.id === current.restaurantId);
          return true;
        });
        if (!options.length) return { status: "error", description: "No suitable replacement found on this menu." };
        options.sort((a, b) => (lessSpicy ? a.spiceLevel - b.spiceLevel : 0) || a.price - b.price);
        const replacement = options[0];
        const newItem: CartItem = {
          ...dishToCartItem(replacement, restName(replacement.restaurantId)),
          quantity: current.quantity,
        };
        c.items[index] = newItem;
        saveCart(userId, recomputeCart(c));
        reply = `Swapped ${current.name} for ${replacement.name} (${SPICE_LABELS[replacement.spiceLevel as SpiceLevel]}, ₹${replacement.price}) at ${restName(current.restaurantId)}. Your new total is ₹${recomputeCart(c).totals.total}.`;
        return { status: "success", description: `Replaced ${current.name} with ${replacement.name}.` };
      });
      const confirmation = buildConfirmation(user, recomputeCart(getCart(userId)));
      updateMessage(conv, assistantId, { confirmation, content: reply, status: "done" });
      await emit({ type: "confirmation", confirmation });
      await streamText(emit, reply);
      await emit({ type: "done", conversationId: conv.id });
      return;
    }

    /* ---- search / recommend ---- */
    const cheaper = /\b(cheaper|less expensive|lower price|budget)\b/.test(text) && cart.items.length > 0 && !parseBudget(text);
    const parsedBudget = parseBudget(text);
    const cheapestInCart = cart.items.length ? Math.min(...cart.items.map((i) => i.price)) : null;

    const filters: Filters = {
      budget: cheaper && cheapestInCart ? Math.max(60, cheapestInCart - 10) : parsedBudget ?? (/\border\b/.test(text) ? user.defaultBudget : null),
      maxEta: parseEta(text),
      vegOnly: /vegetarian|\bveg\b/.test(text) || user.dietaryPreference === "vegetarian",
      jain: /\bjain\b/.test(text) || user.dietaryPreference === "jain",
      allergens: Array.from(new Set([...parseAllergens(message), ...user.allergens])),
      spicy: /\bspicy\b|\bchilli\b|\bhot\b|\bperi peri\b/.test(text),
      mild: /less spicy|\bmild\b/.test(text),
      healthy: /\bhealthy\b|\blight\b|\bsalad\b/.test(text),
      highProtein: /high.?protein|\bprotein\b|\bgym\b/.test(text),
      categoryHint: /\bbiryani\b/.test(text) ? "biryani" : /\bpizza\b/.test(text) ? "pizza" : null,
      nameHint: NAME_HINTS.find((h) => new RegExp(`\\b${h}s?\\b`).test(text)) ?? null,
    };
    if (/\bnon.?veg\b|\bchicken\b|\bmutton\b|\bfish\b/.test(text)) filters.vegOnly = false;
    if (/\bveg\b/.test(text) && !/non.?veg/.test(text)) filters.vegOnly = true;
    if (filters.jain) filters.vegOnly = true;
    filters.spicy = filters.spicy && !filters.mild;

    let picked: ReturnType<typeof pickDishes> = { results: [], totalRestaurants: 0, totalDishes: 0 };

    await runTool(emit, tools, "search_restaurants", "Searching restaurants", "Finding open restaurants that deliver to you…", async () => {
      return { status: "success", description: `Found ${Math.max(filters.maxEta ? 6 : 12, 0)} open restaurants nearby.` };
    });
    await runTool(emit, tools, "check_menus", "Checking menus", "Scanning dishes against your request…", async () => {
      picked = pickDishes(filters);
      return {
        status: "success",
        description: picked.totalDishes
          ? `${picked.totalDishes} suitable dish${picked.totalDishes === 1 ? "" : "es"} across ${picked.totalRestaurants} restaurant${picked.totalRestaurants === 1 ? "" : "s"}.`
          : "No dishes matched all filters.",
      };
    });

    const dietLabel = filters.jain ? "Jain" : filters.vegOnly ? "vegetarian" : "dietary";
    await runTool(emit, tools, "verify_dietary_preferences", "Verifying dietary preferences", "Checking backend-verified dietary data…", async () => {
      if (filters.vegOnly || filters.jain) {
        const ok = picked.results.every((r) => r.dish.dietaryVerified && (filters.jain ? r.dish.isJainFriendly : r.dish.isVeg));
        return ok
          ? { status: "success", description: `${dietLabel[0].toUpperCase()}${dietLabel.slice(1)} requirement satisfied.` }
          : { status: "error", description: "Some dishes are not verified. They were excluded." };
      }
      return { status: "success", description: "No dietary restriction applied." };
    });

    await runTool(emit, tools, "check_allergens", "Checking allergens", "Checking verified allergen data…", async () => {
      const activeAllergens = parseAllergens(message);
      if (!filters.allergens.length) return { status: "success", description: "No allergen restrictions in your profile." };
      const excluded = picked.results.every((r) => r.dish.allergenInfoVerified && !r.dish.allergens.some((a) => filters.allergens.includes(a)));
      const list = (activeAllergens.length ? activeAllergens : filters.allergens).join(", ");
      return excluded
        ? { status: "success", description: `No dishes with ${list} in the selection. Unverified dishes were excluded.` }
        : { status: "error", description: `Some dishes could not be verified for ${list}.` };
    });

    const recommendations: Recommendation[] = picked.results.map((r) => toRecommendation(r.dish, r.dish.restaurantId ? restName(r.dish.restaurantId) : "", r.eta));
    if (recommendations.length) {
      updateMessage(conv, assistantId, { recommendations });
      await emit({ type: "recommendations", items: recommendations });
    }

    let reply: string;
    let confirmation: OrderConfirmation | null = null;

    const orderIntent = /\b(order|add|get me|i'll have|i want)\b/.test(text) && recommendations.length > 0;
    if (!recommendations.length) {
      reply = `I couldn't find a dish that meets all of your requirements${filters.budget ? ` under ₹${filters.budget}` : ""}. Try raising the budget, removing the time limit, or asking for something less restrictive.`;
    } else if (orderIntent) {
      const top = recommendations[0];
      const found = findDish(top.dishId);
      if (!found) {
        reply = "I found an option but it just went out of stock. Please try again.";
      } else {
        let added = false;
        await runTool(emit, tools, "add_to_cart", "Adding items to cart", "Adding your best match to the cart…", async () => {
          const c = recomputeCart(getCart(userId));
          if (c.restaurantId && c.restaurantId !== found.dish.restaurantId) {
            return { status: "error", description: `${c.restaurantName} is already in your cart. Clear it first to order from ${found.restaurant.name}.` };
          }
          const existing = c.items.find((i) => i.dishId === found.dish.id);
          if (existing) existing.quantity = Math.min(10, existing.quantity + 1);
          else c.items.push(dishToCartItem(found.dish, found.restaurant.name));
          c.restaurantId = found.restaurant.id;
          c.restaurantName = found.restaurant.name;
          saveCart(userId, recomputeCart(c));
          added = true;
          return { status: "success", description: `1 item added: ${found.dish.name}.` };
        });
        if (added) {
          const updated = recomputeCart(getCart(userId));
          confirmation = buildConfirmation(user, updated);
          updateMessage(conv, assistantId, { confirmation });
          await emit({ type: "confirmation", confirmation });
          const extra = confirmation?.requiresExtraApproval
            ? ` This total is above ₹${APPROVAL_THRESHOLD}, so it needs an extra approval before I place it.`
            : "";
          reply = `I found ${recommendations.length} option${recommendations.length === 1 ? "" : "s"} that match. I added ${top.name} from ${top.restaurantName} (₹${top.price}) to your cart — it arrives in about ${top.deliveryEtaMinutes} minutes. Review the confirmation and approve it when you're ready. I never place an order without your approval.${extra}`;
        } else {
          reply = `I found ${recommendations.length} option${recommendations.length === 1 ? "" : "s"} that match your request. Pick one below to add it to your cart. Note: ${cart.restaurantName ?? "another restaurant"} is already in your cart.`;
        }
      }
    } else {
      reply = `I found ${recommendations.length} option${recommendations.length === 1 ? "" : "s"} that match your request${cheaper ? " that cost less than what's in your cart" : ""}. Pick one below and I'll add it to your cart.`;
    }

    updateMessage(conv, assistantId, { content: reply, status: "done" });
    await streamText(emit, reply);
    await emit({ type: "done", conversationId: conv.id });
  } catch (err) {
    const msg = err instanceof Error ? err.message : "Something went wrong.";
    updateMessage(conv, assistantId, { status: "error", content: msg });
    await emit({ type: "error", message: msg });
  }
}
