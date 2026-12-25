/**
 * DEVELOPMENT-ONLY MOCK DATASET
 * Generates 120 restaurants and 3,000 dishes deterministically so the UI can
 * render every field before the real backend is connected.
 * Never imported by production API services.
 */
import type { Allergen, Dish, GeoPoint, RestaurantDetail, SpiceLevel } from "@/types";

/* Deterministic PRNG (mulberry32) */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const IMG = (id: string, w = 640) =>
  `https://images.unsplash.com/photo-${id}?auto=format&fit=crop&w=${w}&h=${Math.round(w * 0.66)}&q=70`;

const RESTAURANT_IMAGES = [
  IMG("1517248135467-4c7edcad34c4", 800),
  IMG("1414235077428-338989a2e8c0", 800),
  IMG("1555396273-367ea4eb4db5", 800),
  IMG("1552566626-52f8b828add9", 800),
  IMG("1466978913421-dad2ebd01d17", 800),
  IMG("1559339352-11d035aa65de", 800),
  IMG("1544148103-0773bf10d330", 800),
  IMG("1550966871-3ed3cdb5ed0c", 800),
  IMG("1514933651103-005eec06c04b", 800),
  IMG("1533777857889-4be7c70b33f7", 800),
];

const DISH_IMAGES: Record<string, string[]> = {
  "North Indian": [IMG("1631452180519-c014fe946bc7"), IMG("1585937421612-70a008356fbe"), IMG("1565557623262-b51c2513a641"), IMG("1601050690597-df0568f70950")],
  "South Indian": [IMG("1630383249896-424e482df921"), IMG("1668236543090-82eba5ee5976"), IMG("1589301760014-d929f3979dbc"), IMG("1626132647523-66f5bf380027")],
  Chinese: [IMG("1585032226651-759b368d7246"), IMG("1525755662778-989d0524087e"), IMG("1603133872878-684f208fb84b")],
  Italian: [IMG("1565299624946-b28f40a0ae38"), IMG("1574071318508-1cdbab80d002"), IMG("1621996346565-e3dbc646d9a9")],
  Mexican: [IMG("1565299585323-38d6b0865b47"), IMG("1551504734-5ee1c4a1479b"), IMG("1613514785940-daed07799d9b")],
  Thai: [IMG("1559314809-0d155014e29e"), IMG("1455619452474-d2be8b1e70cd"), IMG("1569718212165-3a8278d5f624")],
  Healthy: [IMG("1512621776951-a57141f2eefd"), IMG("1540420773420-3366772f4999"), IMG("1546069901-ba9599a7e63c")],
  Biryani: [IMG("1599043513900-ed6fe01d3833"), IMG("1589302168068-964664d93dc0"), IMG("1633945274405-b6c8069047b0"), IMG("1642821373181-696a54913e93")],
  Burgers: [IMG("1568901346375-23c9450c58cd"), IMG("1550547660-d9450f859349"), IMG("1571091718767-18b5b1457add")],
  Pizza: [IMG("1565299624946-b28f40a0ae38"), IMG("1574071318508-1cdbab80d002"), IMG("1604382354936-07c5d9983bd3")],
  Desserts: [IMG("1551024506-0bccd828d307"), IMG("1563729784474-d77dbb933a9e"), IMG("1578985545062-69928b1d9587")],
  Beverages: [IMG("1544145945-f90425340c7e"), IMG("1497515114629-f71d768fd07c"), IMG("1544787219-7f47ccb76574")],
};

interface DishTemplate {
  name: string;
  category: string;
  isVeg: boolean;
  spice: SpiceLevel;
  allergens: Allergen[];
  jain?: boolean;
  base: number;
}

const T = (
  name: string,
  category: string,
  isVeg: boolean,
  spice: SpiceLevel,
  allergens: Allergen[],
  base: number,
  jain = false,
): DishTemplate => ({ name, category, isVeg, spice, allergens, base, jain });

const LIBRARY: Record<string, DishTemplate[]> = {
  "North Indian": [
    T("Paneer Tikka", "Starters", true, 2, ["dairy"], 249, true),
    T("Chicken Tikka", "Starters", false, 2, ["dairy"], 299),
    T("Veg Seekh Kebab", "Starters", true, 1, [], 199, true),
    T("Paneer Butter Masala", "Mains", true, 0, ["dairy"], 279, true),
    T("Dal Makhani", "Mains", true, 0, ["dairy"], 229, true),
    T("Kadai Chicken", "Mains", false, 2, ["dairy"], 319),
    T("Chole Bhature", "Mains", true, 1, ["gluten"], 189, true),
    T("Butter Chicken", "Mains", false, 1, ["dairy"], 349),
    T("Garlic Naan", "Breads", true, 0, ["gluten", "dairy"], 60, true),
    T("Tandoori Roti", "Breads", true, 0, ["gluten"], 40, true),
    T("Gulab Jamun", "Desserts", true, 0, ["dairy", "gluten"], 99, true),
  ],
  "South Indian": [
    T("Masala Dosa", "Dosa", true, 1, [], 149, true),
    T("Mysore Masala Dosa", "Dosa", true, 2, [], 179, true),
    T("Medu Vada", "Starters", true, 1, [], 99, true),
    T("Idli Sambar", "Tiffins", true, 0, [], 89, true),
    T("Rasam", "Soups", true, 2, [], 79, true),
    T("Chettinad Chicken", "Mains", false, 3, [], 329),
    T("Vegetable Kurma", "Mains", true, 1, ["dairy"], 219, true),
    T("Curd Rice", "Mains", true, 0, ["dairy"], 139, true),
    T("Filter Coffee", "Beverages", true, 0, ["dairy"], 59, true),
    T("Payasam", "Desserts", true, 0, ["dairy"], 109, true),
  ],
  Chinese: [
    T("Veg Hakka Noodles", "Noodles", true, 1, ["gluten", "soy"], 189, true),
    T("Chilli Paneer", "Starters", true, 2, ["soy"], 249, true),
    T("Chicken Manchurian", "Starters", false, 2, ["soy", "gluten"], 289),
    T("Veg Spring Rolls", "Starters", true, 1, ["gluten", "soy"], 179, true),
    T("Schezwan Fried Rice", "Rice", true, 3, ["soy"], 209, true),
    T("Kung Pao Chicken", "Mains", false, 2, ["peanuts", "soy"], 319),
    T("Chilli Garlic Noodles", "Noodles", true, 2, ["gluten", "soy"], 199, true),
    T("Veg Manchow Soup", "Soups", true, 2, ["soy"], 149, true),
    T("Honey Chilli Potato", "Starters", true, 1, ["gluten"], 169, true),
  ],
  Italian: [
    T("Margherita Pizza", "Pizza", true, 0, ["gluten", "dairy"], 299, true),
    T("Farmhouse Pizza", "Pizza", true, 0, ["gluten", "dairy"], 399, true),
    T("Paneer Tikka Pizza", "Pizza", true, 1, ["gluten", "dairy"], 449, true),
    T("Pasta Arrabbiata", "Pasta", true, 2, ["gluten"], 329, true),
    T("Alfredo Pasta", "Pasta", true, 0, ["gluten", "dairy"], 349, true),
    T("Chicken Lasagna", "Mains", false, 0, ["gluten", "dairy"], 449),
    T("Garlic Bread", "Sides", true, 0, ["gluten", "dairy"], 149, true),
    T("Tiramisu", "Desserts", true, 0, ["gluten", "dairy"], 249, true),
  ],
  Mexican: [
    T("Paneer Taco", "Tacos", true, 2, ["gluten", "dairy"], 229, true),
    T("Chicken Burrito", "Burritos", false, 2, ["gluten", "dairy"], 349),
    T("Bean & Cheese Quesadilla", "Quesadilla", true, 1, ["gluten", "dairy"], 269, true),
    T("Loaded Nachos", "Starters", true, 1, ["dairy"], 239, true),
    T("Mexican Rice Bowl", "Bowls", true, 2, [], 249, true),
    T("Chipotle Chicken Bowl", "Bowls", false, 2, [], 369),
    T("Guacamole & Chips", "Sides", true, 0, [], 219, true),
    T("Churros", "Desserts", true, 0, ["gluten", "dairy"], 179, true),
  ],
  Thai: [
    T("Thai Green Curry", "Curries", true, 2, [], 329, true),
    T("Thai Red Curry", "Curries", false, 3, [], 379),
    T("Pad Thai Noodles", "Noodles", true, 1, ["peanuts", "soy"], 299, true),
    T("Tom Yum Soup", "Soups", false, 2, ["shellfish"], 249),
    T("Thai Spring Rolls", "Starters", true, 1, ["soy"], 199, true),
    T("Basil Chilli Tofu", "Mains", true, 2, ["soy"], 279, true),
    T("Thai Iced Tea", "Beverages", true, 0, ["dairy"], 129, true),
  ],
  Healthy: [
    T("Quinoa Buddha Bowl", "Bowls", true, 0, [], 329, true),
    T("Grilled Chicken Salad", "Salads", false, 0, [], 349),
    T("Paneer Protein Bowl", "Bowls", true, 0, ["dairy"], 319, true),
    T("Avocado Toast", "Breakfast", true, 0, ["gluten"], 249, true),
    T("Sprout Salad", "Salads", true, 0, [], 179, true),
    T("Oats & Berry Bowl", "Breakfast", true, 0, ["gluten"], 219, true),
    T("Grilled Fish & Greens", "Mains", false, 0, ["shellfish"], 449),
    T("Cold Pressed Juice", "Beverages", true, 0, [], 149, true),
  ],
  Biryani: [
    T("Hyderabadi Veg Biryani", "Biryani", true, 2, ["dairy"], 289, true),
    T("Paneer Dum Biryani", "Biryani", true, 1, ["dairy"], 319, true),
    T("Chicken Dum Biryani", "Biryani", false, 2, ["dairy"], 389),
    T("Mutton Hyderabadi Biryani", "Biryani", false, 3, ["dairy"], 499),
    T("Egg Biryani", "Biryani", false, 2, ["dairy"], 279),
    T("Veg Pulao", "Rice", true, 0, [], 199, true),
    T("Mirchi Ka Salan", "Sides", true, 2, ["peanuts"], 129, true),
    T("Raita", "Sides", true, 0, ["dairy"], 79, true),
    T("Double Ka Meetha", "Desserts", true, 0, ["dairy", "gluten"], 149, true),
  ],
  Burgers: [
    T("Classic Veg Burger", "Burgers", true, 0, ["gluten", "dairy", "soy"], 149, true),
    T("Paneer Makhani Burger", "Burgers", true, 1, ["gluten", "dairy", "soy"], 199, true),
    T("Crispy Chicken Burger", "Burgers", false, 1, ["gluten", "dairy", "soy"], 229),
    T("Spicy Peri Peri Burger", "Burgers", false, 2, ["gluten", "dairy", "soy"], 249),
    T("Loaded Fries", "Sides", true, 0, ["dairy"], 149, true),
    T("Peri Peri Fries", "Sides", true, 1, [], 129, true),
    T("Chocolate Shake", "Beverages", true, 0, ["dairy"], 169, true),
    T("Veg Nuggets", "Sides", true, 0, ["gluten", "soy"], 139, true),
  ],
  Pizza: [
    T("Cheese Burst Margherita", "Pizza", true, 0, ["gluten", "dairy"], 349, true),
    T("Veggie Delight Pizza", "Pizza", true, 0, ["gluten", "dairy"], 399, true),
    T("Peppy Paneer Pizza", "Pizza", true, 1, ["gluten", "dairy"], 429, true),
    T("Pepperoni Pizza", "Pizza", false, 1, ["gluten", "dairy"], 499),
    T("Chicken Tikka Pizza", "Pizza", false, 2, ["gluten", "dairy"], 479),
    T("Stuffed Garlic Bread", "Sides", true, 0, ["gluten", "dairy"], 169, true),
    T("Pasta Italiano", "Pasta", true, 1, ["gluten", "dairy"], 299, true),
    T("Choco Lava Cake", "Desserts", true, 0, ["gluten", "dairy"], 149, true),
  ],
  Desserts: [
    T("Molten Chocolate Cake", "Cakes", true, 0, ["gluten", "dairy"], 219, true),
    T("New York Cheesecake", "Cakes", true, 0, ["gluten", "dairy"], 269, true),
    T("Red Velvet Pastry", "Pastries", true, 0, ["gluten", "dairy"], 179, true),
    T("Mango Sorbet", "Ice Cream", true, 0, [], 149, true),
    T("Belgian Waffle", "Waffles", true, 0, ["gluten", "dairy"], 229, true),
    T("Brownie Sundae", "Ice Cream", true, 0, ["gluten", "dairy"], 249, true),
    T("Kulfi Falooda", "Ice Cream", true, 0, ["dairy", "gluten"], 199, true),
  ],
  Beverages: [
    T("Masala Chai", "Tea", true, 0, ["dairy"], 49, true),
    T("Cold Coffee", "Coffee", true, 0, ["dairy"], 139, true),
    T("Fresh Lime Soda", "Coolers", true, 0, [], 99, true),
    T("Mango Lassi", "Shakes", true, 0, ["dairy"], 129, true),
    T("Iced Americano", "Coffee", false, 0, [], 119, true),
    T("Chocolate Frappe", "Coffee", true, 0, ["dairy"], 179, true),
    T("Virgin Mojito", "Coolers", true, 0, [], 129, true),
  ],
};

const NAME_A = ["Royal", "Spice", "Urban", "Little", "The", "Cozy", "Golden", "Green", "Flavours of", "Annapurna", "Tandoori", "Saffron", "Rasoi", "Kitchen", "Casa", "Bombay", "Kolkata", "Coastal", "Rustic", "Moti Mahal"];
const NAME_B = ["Kitchen", "House", "Express", "Table", "Bistro", "Dhaba", "Corner", "Cafe", "Grill", "Bites", "Affair", "Junction", "Pot", "Story", "Hub"];
const AREAS: { name: string; location: GeoPoint }[] = [
  { name: "Indiranagar", location: { lat: 12.9784, lng: 77.6408 } },
  { name: "Koramangala", location: { lat: 12.9352, lng: 77.6245 } },
  { name: "HSR Layout", location: { lat: 12.9121, lng: 77.6446 } },
  { name: "Whitefield", location: { lat: 12.9698, lng: 77.75 } },
  { name: "Jayanagar", location: { lat: 12.9299, lng: 77.5826 } },
  { name: "MG Road", location: { lat: 12.9756, lng: 77.6068 } },
  { name: "Electronic City", location: { lat: 12.8399, lng: 77.677 } },
  { name: "Rajajinagar", location: { lat: 12.9915, lng: 77.5548 } },
  { name: "Hebbal", location: { lat: 13.0358, lng: 77.597 } },
  { name: "Marathahalli", location: { lat: 12.9591, lng: 77.6974 } },
  { name: "Malleshwaram", location: { lat: 13.0068, lng: 77.5695 } },
  { name: "Basavanagudi", location: { lat: 12.9422, lng: 77.5738 } },
  { name: "JP Nagar", location: { lat: 12.9063, lng: 77.5857 } },
  { name: "Banashankari", location: { lat: 12.925, lng: 77.5468 } },
  { name: "Yelahanka", location: { lat: 13.1007, lng: 77.5963 } },
];

const CATEGORY_ORDER = ["Recommended", "Starters", "Mains", "Rice", "Breads", "Desserts", "Beverages"];

export const RESTAURANT_COUNT = 120;
export const DISHES_PER_RESTAURANT = 25;

export interface MockDatabase {
  restaurants: RestaurantDetail[];
  dishes: Dish[];
}

let cached: MockDatabase | null = null;

export function getMockDatabase(): MockDatabase {
  if (cached) return cached;
  const rand = rng(20261222);
  const cuisines = Object.keys(LIBRARY);
  const restaurants: RestaurantDetail[] = [];
  const dishes: Dish[] = [];

  for (let i = 0; i < RESTAURANT_COUNT; i++) {
    const id = `r${i + 1}`;
    const primary = cuisines[i % cuisines.length];
    const secondary = cuisines[Math.floor(rand() * cuisines.length)];
    const restCuisines = primary === secondary ? [primary] : [primary, secondary];
    const name = `${NAME_A[Math.floor(rand() * NAME_A.length)]} ${NAME_B[Math.floor(rand() * NAME_B.length)]}`;
    const isVegOnly = rand() < 0.28;
    const jainFriendly = rand() < 0.5;
    const rating = Number((3.5 + rand() * 1.5).toFixed(1));
    const eta = 15 + Math.floor(rand() * 45);
    const image = RESTAURANT_IMAGES[i % RESTAURANT_IMAGES.length];
    const areaInfo = AREAS[i % AREAS.length];
    const area = areaInfo.name;
    const isOpen = rand() > 0.12;
    const priceForTwo = 250 + Math.floor(rand() * 12) * 50;

    const tags: string[] = [];
    if (rating >= 4.5) tags.push("Top rated");
    if (eta <= 25) tags.push("Fast delivery");
    if (isVegOnly) tags.push("Pure veg");
    if (priceForTwo <= 500) tags.push("Budget friendly");
    if (jainFriendly) tags.push("Jain friendly");

    restaurants.push({
      id,
      name,
      image,
      banner: image,
      cuisines: restCuisines,
      rating,
      ratingCount: 80 + Math.floor(rand() * 2400),
      deliveryEtaMinutes: eta,
      deliveryFee: rand() < 0.35 ? 0 : 19 + Math.floor(rand() * 4) * 10,
      isOpen,
      priceForTwo,
      area,
      vegOnly: isVegOnly,
      jainFriendly,
      tags,
      location: areaInfo.location,
      description: `${name} serves ${restCuisines.join(" and ")} favourites in ${area}.`,
      address: `${10 + i}, ${area} Main Road`,
    });

    // Build 25 dishes for this restaurant
    const pool: DishTemplate[] = [];
    restCuisines.forEach((c) => pool.push(...LIBRARY[c]));
    const seen = new Set<string>();
    let count = 0;
    let cursor = 0;
    while (count < DISHES_PER_RESTAURANT) {
      const tpl = pool[cursor % pool.length];
      const variant = Math.floor(cursor / pool.length);
      cursor++;
      if (isVegOnly && !tpl.isVeg) continue;
      let dishName = tpl.name;
      if (variant === 1) dishName = `${tpl.name} (House Special)`;
      if (variant >= 2) dishName = `${tpl.name} (Chef's Pick ${variant})`;
      const key = dishName.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);

      const priceJitter = Math.round((rand() * 60 - 20) / 10) * 10;
      const price = Math.max(49, tpl.base + priceJitter + variant * 30);
      const spice: SpiceLevel = Math.min(3, Math.max(0, tpl.spice + (rand() < 0.15 ? 1 : 0) - (rand() < 0.1 ? 1 : 0))) as SpiceLevel;
      const imgList = DISH_IMAGES[primary] ?? DISH_IMAGES["North Indian"];
      const jain = jainFriendly && (tpl.jain ?? false);
      const spiceNote = spice > 0 && !tpl.allergens.includes("dairy") && tpl.isVeg && rand() < 0.4;
      const allergens: Allergen[] = [...tpl.allergens];
      if (spiceNote && !allergens.includes("peanuts")) allergens.push("peanuts");

      dishes.push({
        id: `${id}-d${count + 1}`,
        restaurantId: id,
        name: dishName,
        description: `${tpl.isVeg ? "Vegetarian" : "Non-vegetarian"} ${tpl.category.toLowerCase()} · ${tpl.name}. Prepared fresh to order.`,
        image: imgList[(count + i) % imgList.length],
        price,
        category: tpl.category,
        isVeg: tpl.isVeg,
        isJainFriendly: jain,
        spiceLevel: spice,
        allergens,
        prepTimeMinutes: 10 + Math.floor(rand() * 20),
        rating: Number((3.6 + rand() * 1.4).toFixed(1)),
        isAvailable: rand() > 0.05,
        dietaryVerified: rand() > 0.06,
        allergenInfoVerified: rand() > 0.1,
      });
      count++;
    }
  }

  cached = { restaurants, dishes };
  return cached;
}

export { CATEGORY_ORDER, AREAS };
