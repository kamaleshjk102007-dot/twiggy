/**
 * Smart food & restaurant photography resolver.
 *
 * Replaces the old 6-photo ID hash with curated, verified real Unsplash
 * photography matched to dish names and cuisines, with per-view deduplication
 * so cards never repeat the same image side by side.
 */

const unsplash = (id: string, w = 800, h?: number) => {
  const height = h ?? Math.round(w * 0.66);
  return `https://images.unsplash.com/photo-${id}?auto=format&fit=crop&w=${w}&h=${height}&q=80`;
};

export const LOCAL_FALLBACK_PHOTOS = [
  "/images/food-01-indian.jpg",
  "/images/food-05-biryani.jpg",
  "/images/food-07-pizza.jpg",
  "/images/food-09-burger.jpg",
  "/images/food-13-salad.jpg",
  "/images/food-15-dessert.jpg",
  "/images/food-19-bbq.jpg",
  "/images/food-21-seafood.jpg",
];

function hashString(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** Extract a stable numeric seed (e.g. "R001" -> 1, "r42" -> 42) for even spread across pools. */
function numericSeed(id: string | number | null | undefined): number {
  const raw = String(id ?? "");
  const digits = raw.match(/\d+/g);
  if (digits && digits.length > 0) {
    return parseInt(digits[digits.length - 1], 10);
  }
  return hashString(raw);
}

/** Returns true only when a URL points to a real raster photograph (not a generated SVG placeholder). */
export function isRealPhotoUrl(url?: string | null): url is string {
  if (!url) return false;
  const trimmed = url.trim();
  if (!trimmed) return false;
  const lower = trimmed.toLowerCase();
  // Reject backend SVG placeholder routes & data URIs
  if (lower.includes("/media/") || lower.endsWith(".svg") || lower.includes(".svg?") || lower.startsWith("data:image/svg")) {
    return false;
  }
  if (lower.startsWith("https://images.unsplash.com/") || lower.startsWith("/images/")) {
    return true;
  }
  // Allow other https raster photo URLs
  if (lower.startsWith("https://") && /\.(jpe?g|png|webp|avif)(\?|$)/i.test(lower)) {
    return true;
  }
  return false;
}

export function getLocalFallbackImage(id?: string | number | null): string {
  return LOCAL_FALLBACK_PHOTOS[hashString(String(id ?? "twiggy")) % LOCAL_FALLBACK_PHOTOS.length];
}

/* -------------------------------------------------------------------------- */
/* Verified Unsplash photo IDs (all verified HTTP 200)                        */
/* -------------------------------------------------------------------------- */

const CUISINE_RESTAURANT_IDS: Record<string, string[]> = {
  "North Indian": [
    "1585937421612-70a008356fbe", // North Indian curry spread
    "1603894584373-5ac82b2ae398", // Butter chicken bowl
    "1546833999-b9f581a1996d",    // Indian thali feast
    "1631452180519-c014fe946bc7", // Paneer tikka masala
    "1567337710282-00832b415979", // Indian platter
    "1565557623262-b51c2513a641", // Spiced Indian curry
    "1626777552726-4a6b54c97e46", // Indian dinner table
    "1596797038530-2c107229654b", // Dal & Indian bowls
    "1567188040759-fb8a883dc6d8", // Paneer tikka skewers
    "1599487488170-d11ec9c172f0", // Tandoori chicken
    "1574653853027-5382a3d23a15", // Indian spiced curry
  ],
  "South Indian": [
    "1668236543090-82eba5ee5976", // Masala dosa platter
    "1630383249896-424e482df921", // Crispy dosa with chutneys
    "1589301760014-d929f3979dbc", // Idli sambar
    "1626132647523-66f5bf380027", // Medu vada / South Indian
    "1516714435131-44d6b64dc6a2", // Lemon rice / South Indian rice
    "1546833999-b9f581a1996d",    // Traditional thali
    "1567337710282-00832b415979", // Banana-leaf / thali style
    "1585937421612-70a008356fbe", // South Indian curry & rice
  ],
  Biryani: [
    "1589302168068-964664d93dc0", // Hyderabadi biryani
    "1633945274405-b6c8069047b0", // Saffron dum biryani
    "1599043513900-ed6fe01d3833", // Clay-pot biryani
    "1642821373181-696a54913e93", // Spiced chicken biryani
    "1512058564366-18510be2db19", // Aromatic rice bowl
    "1516714435131-44d6b64dc6a2", // Jeera/herb rice
    "1565557623262-b51c2513a641", // Masala curry with rice
  ],
  Chinese: [
    "1585032226651-759b368d7246", // Hakka noodles
    "1525755662778-989d0524087e", // Chilli paneer / stir-fry
    "1603133872878-684f208fb84b", // Fried rice wok
    "1569718212165-3a8278d5f624", // Spicy noodle bowl
    "1552611052-33e04de081de",    // Garlic noodles
    "1526318896980-cf78c088247c", // Asian noodles
    "1563245372-f21724e3856d",    // Dim sum / dumplings
    "1534422298391-e4f8c172dddb", // Dumpling platter
  ],
  Seafood: [
    "1519708227418-c8fd9a32b7a2", // Pan-seared fish fillet
    "1565680018434-b513d5e5fd47", // Spiced garlic prawns
    "1559737558-2f5a35f4523b",    // Grilled prawns platter
    "1535400255456-984241443b29", // Coastal seafood spread
    "1467003909585-2f8a72700288", // Herb-crusted fish
    "1559847844-5315695dadae",    // Seafood bowl
    "1555939594-58d7cb561ad1",    // Grilled platter
  ],
  "Street Food": [
    "1606491956689-2ea866880c84", // Pav bhaji
    "1601050690117-94f5f6fa8bd7", // Crispy samosa & chaat
    "1601050690597-df0568f70950", // Street food snacks
    "1625398407796-82650a8c135f", // Indian chaat plate
    "1626132647523-66f5bf380027", // Golden fried vada
    "1567188040759-fb8a883dc6d8", // Skewers & tikka
    "1551504734-5ee1c4a1479b",    // Street tacos/rolls
    "1529042410759-befb1204b468", // Savory bites
  ],
  Healthy: [
    "1512621776951-a57141f2eefd", // Rainbow Buddha bowl
    "1546069901-ba9599a7e63c",    // Fresh protein salad bowl
    "1540420773420-3366772f4999", // Harvest greens
    "1543339308-43e59d6b73a6",    // Quinoa grain bowl
    "1505253758473-96b7015fcd40", // Smoothie & grain bowl
    "1490645935967-10de6ba17061", // Avocado & greens
    "1511690656952-34342bb7c2f2", // Balanced meal bowl
    "1547496502-affa22d38842",    // Sprouts & veggie bowl
    "1540189549336-e6e99c3679fe", // Crisp garden salad
    "1551248429-40975aa4de74",    // Fresh chopped salad
    "1482049016688-2d3e1b311543", // Avocado toast brunch
  ],
  Desserts: [
    "1551024506-0bccd828d307",    // Sweet desserts assortment
    "1606313564200-e75d5e30476c", // Warm chocolate brownie
    "1563729784474-d77dbb933a9e", // Layered cake slice
    "1578985545062-69928b1d9587", // Rich chocolate cake
    "1587314168485-3236d6710814", // Plated dessert
    "1565958011703-44f9829ba187", // Berry cheesecake
    "1488477181946-6428a0291777", // Fruit custard parfait
    "1551024601-bec78aea704b",    // Glazed sweet treats
  ],
  Italian: [
    "1565299624946-b28f40a0ae38",
    "1574071318508-1cdbab80d002",
    "1621996346565-e3dbc646d9a9",
    "1473093295043-cdd812d0e601",
    "1604382354936-07c5d9983bd3",
  ],
  Mexican: [
    "1565299585323-38d6b0865b47",
    "1551504734-5ee1c4a1479b",
    "1613514785940-daed07799d9b",
  ],
  Thai: [
    "1559314809-0d155014e29e",
    "1455619452474-d2be8b1e70cd",
    "1569718212165-3a8278d5f624",
    "1552611052-33e04de081de",
  ],
  Burgers: [
    "1568901346375-23c9450c58cd",
    "1550547660-d9450f859349",
    "1571091718767-18b5b1457add",
    "1565299507177-b0ac66763828",
  ],
  Pizza: [
    "1565299624946-b28f40a0ae38",
    "1574071318508-1cdbab80d002",
    "1604382354936-07c5d9983bd3",
  ],
  Beverages: [
    "1544145945-f90425340c7e",
    "1497515114629-f71d768fd07c",
    "1544787219-7f47ccb76574",
  ],
};

/** Large ambient dining & food spread pool used to prevent duplicate restaurant cards across pages. */
const GENERAL_RESTAURANT_POOL = [
  "1517248135467-4c7edcad34c4",
  "1414235077428-338989a2e8c0",
  "1555396273-367ea4eb4db5",
  "1552566626-52f8b828add9",
  "1466978913421-dad2ebd01d17",
  "1559339352-11d035aa65de",
  "1544148103-0773bf10d330",
  "1550966871-3ed3cdb5ed0c",
  "1514933651103-005eec06c04b",
  "1533777857889-4be7c70b33f7",
  "1504674900247-0877df9cc836",
  "1498837167922-ddd27525d352",
  "1476224203421-9ac39bcb3327",
  "1606787366850-de6330128bfc",
  "1555939594-58d7cb561ad1",
  "1540189549336-e6e99c3679fe",
  "1567337710282-00832b415979",
  "1626777552726-4a6b54c97e46",
  "1585937421612-70a008356fbe",
  "1546833999-b9f581a1996d",
  "1574653853027-5382a3d23a15",
  "1631452180519-c014fe946bc7",
  "1603894584373-5ac82b2ae398",
  "1565557623262-b51c2513a641",
  "1589302168068-964664d93dc0",
  "1633945274405-b6c8069047b0",
  "1599043513900-ed6fe01d3833",
  "1642821373181-696a54913e93",
  "1668236543090-82eba5ee5976",
  "1630383249896-424e482df921",
  "1589301760014-d929f3979dbc",
  "1626132647523-66f5bf380027",
  "1606491956689-2ea866880c84",
  "1601050690117-94f5f6fa8bd7",
  "1601050690597-df0568f70950",
  "1625398407796-82650a8c135f",
  "1585032226651-759b368d7246",
  "1525755662778-989d0524087e",
  "1603133872878-684f208fb84b",
  "1569718212165-3a8278d5f624",
  "1552611052-33e04de081de",
  "1526318896980-cf78c088247c",
  "1563245372-f21724e3856d",
  "1534422298391-e4f8c172dddb",
  "1519708227418-c8fd9a32b7a2",
  "1565680018434-b513d5e5fd47",
  "1559737558-2f5a35f4523b",
  "1535400255456-984241443b29",
  "1467003909585-2f8a72700288",
  "1559847844-5315695dadae",
  "1512621776951-a57141f2eefd",
  "1546069901-ba9599a7e63c",
  "1540420773420-3366772f4999",
  "1543339308-43e59d6b73a6",
  "1505253758473-96b7015fcd40",
  "1490645935967-10de6ba17061",
  "1511690656952-34342bb7c2f2",
  "1547496502-affa22d38842",
  "1551248429-40975aa4de74",
  "1482049016688-2d3e1b311543",
  "1551024506-0bccd828d307",
  "1606313564200-e75d5e30476c",
  "1563729784474-d77dbb933a9e",
  "1578985545062-69928b1d9587",
  "1587314168485-3236d6710814",
  "1565958011703-44f9829ba187",
  "1488477181946-6428a0291777",
  "1551024601-bec78aea704b",
  "1565299624946-b28f40a0ae38",
  "1574071318508-1cdbab80d002",
  "1621996346565-e3dbc646d9a9",
  "1473093295043-cdd812d0e601",
  "1568901346375-23c9450c58cd",
  "1550547660-d9450f859349",
  "1571091718767-18b5b1457add",
  "1565299507177-b0ac66763828",
];

/** Ordered dish-name keyword matchers covering all 47 real dataset dishes + mock cuisines. */
const DISH_KEYWORD_RULES: { keywords: string[]; ids: string[] }[] = [
  // Biryani & rice
  {
    keywords: ["hyderabadi chicken biryani", "mutton biryani", "chicken dum biryani", "biryani"],
    ids: ["1589302168068-964664d93dc0", "1633945274405-b6c8069047b0", "1599043513900-ed6fe01d3833", "1642821373181-696a54913e93"],
  },
  {
    keywords: ["schezwan fried rice", "egg fried rice", "fried rice"],
    ids: ["1603133872878-684f208fb84b", "1512058564366-18510be2db19"],
  },
  {
    keywords: ["jeera rice", "lemon rice", "curd rice", "pulao", "khichdi"],
    ids: ["1516714435131-44d6b64dc6a2", "1512058564366-18510be2db19", "1543339308-43e59d6b73a6"],
  },

  // South Indian
  {
    keywords: ["mysore masala dosa", "masala dosa", "dosa"],
    ids: ["1668236543090-82eba5ee5976", "1630383249896-424e482df921"],
  },
  {
    keywords: ["idli", "sambar", "upma", "rava upma"],
    ids: ["1589301760014-d929f3979dbc", "1626132647523-66f5bf380027"],
  },
  {
    keywords: ["medu vada", "vada"],
    ids: ["1626132647523-66f5bf380027", "1589301760014-d929f3979dbc"],
  },
  {
    keywords: ["chettinad chicken", "chettinad"],
    ids: ["1599487488170-d11ec9c172f0", "1565557623262-b51c2513a641", "1603894584373-5ac82b2ae398"],
  },

  // Street Food / Chaat
  {
    keywords: ["pav bhaji"],
    ids: ["1606491956689-2ea866880c84", "1625398407796-82650a8c135f"],
  },
  {
    keywords: ["vada pav", "dabeli"],
    ids: ["1601050690117-94f5f6fa8bd7", "1606491956689-2ea866880c84", "1565299507177-b0ac66763828"],
  },
  {
    keywords: ["pani puri", "bhel puri", "sprouts chaat", "chaat", "samosa"],
    ids: ["1625398407796-82650a8c135f", "1601050690117-94f5f6fa8bd7", "1601050690597-df0568f70950"],
  },
  {
    keywords: ["kathi roll", "chicken kathi roll", "roll", "wrap", "burrito"],
    ids: ["1551504734-5ee1c4a1479b", "1613514785940-daed07799d9b", "1565299585323-38d6b0865b47"],
  },

  // North Indian
  {
    keywords: ["butter chicken", "kadai chicken", "rogan josh", "chicken curry"],
    ids: ["1603894584373-5ac82b2ae398", "1565557623262-b51c2513a641", "1574653853027-5382a3d23a15"],
  },
  {
    keywords: ["paneer butter masala", "kadai paneer", "chilli paneer", "paneer tikka"],
    ids: ["1631452180519-c014fe946bc7", "1567188040759-fb8a883dc6d8", "1585937421612-70a008356fbe"],
  },
  {
    keywords: ["dal makhani", "dal"],
    ids: ["1596797038530-2c107229654b", "1574653853027-5382a3d23a15"],
  },
  {
    keywords: ["chole bhature", "chole", "bhature"],
    ids: ["1626777552726-4a6b54c97e46", "1567337710282-00832b415979", "1601050690597-df0568f70950"],
  },
  {
    keywords: ["aloo paratha", "paratha", "naan", "roti"],
    ids: ["1567337710282-00832b415979", "1546833999-b9f581a1996d", "1626777552726-4a6b54c97e46"],
  },
  {
    keywords: ["veg thali", "thali"],
    ids: ["1546833999-b9f581a1996d", "1567337710282-00832b415979", "1626777552726-4a6b54c97e46"],
  },
  {
    keywords: ["chicken tikka", "tandoori", "kebab", "seekh"],
    ids: ["1599487488170-d11ec9c172f0", "1567188040759-fb8a883dc6d8", "1555939594-58d7cb561ad1"],
  },

  // Seafood
  {
    keywords: ["prawn curry", "prawn", "shrimp"],
    ids: ["1565680018434-b513d5e5fd47", "1559737558-2f5a35f4523b"],
  },
  {
    keywords: ["crab masala", "crab", "seafood"],
    ids: ["1535400255456-984241443b29", "1559847844-5315695dadae", "1559737558-2f5a35f4523b"],
  },
  {
    keywords: ["fish fry", "grilled fish", "salmon", "fish"],
    ids: ["1519708227418-c8fd9a32b7a2", "1467003909585-2f8a72700288"],
  },

  // Chinese / Asian
  {
    keywords: ["hakka noodles", "garlic noodles", "pad thai", "noodles"],
    ids: ["1585032226651-759b368d7246", "1569718212165-3a8278d5f624", "1552611052-33e04de081de", "1526318896980-cf78c088247c"],
  },
  {
    keywords: ["manchurian", "kung pao", "chilli garlic", "tofu"],
    ids: ["1525755662778-989d0524087e", "1559314809-0d155014e29e", "1529042410759-befb1204b468"],
  },
  {
    keywords: ["spring roll", "momo", "dumpling", "dim sum"],
    ids: ["1563245372-f21724e3856d", "1534422298391-e4f8c172dddb"],
  },
  {
    keywords: ["thai green curry", "thai red curry", "tom yum", "soup"],
    ids: ["1455619452474-d2be8b1e70cd", "1559314809-0d155014e29e"],
  },

  // Healthy
  {
    keywords: ["quinoa salad", "quinoa", "buddha bowl"],
    ids: ["1543339308-43e59d6b73a6", "1512621776951-a57141f2eefd", "1511690656952-34342bb7c2f2"],
  },
  {
    keywords: ["grilled chicken bowl", "protein bowl", "grilled chicken salad"],
    ids: ["1546069901-ba9599a7e63c", "1540420773420-3366772f4999", "1505253758473-96b7015fcd40"],
  },
  {
    keywords: ["paneer tikka salad", "salad", "sprout"],
    ids: ["1540189549336-e6e99c3679fe", "1551248429-40975aa4de74", "1547496502-affa22d38842", "1490645935967-10de6ba17061"],
  },
  {
    keywords: ["avocado toast", "oats", "berry bowl"],
    ids: ["1482049016688-2d3e1b311543", "1505253758473-96b7015fcd40"],
  },

  // Desserts
  {
    keywords: ["chocolate brownie", "brownie", "lava cake", "chocolate cake"],
    ids: ["1606313564200-e75d5e30476c", "1578985545062-69928b1d9587"],
  },
  {
    keywords: ["gulab jamun", "rasmalai", "payasam", "kulfi", "double ka meetha"],
    ids: ["1587314168485-3236d6710814", "1551024601-bec78aea704b", "1551024506-0bccd828d307"],
  },
  {
    keywords: ["fruit custard", "custard", "sorbet", "ice cream", "sundae"],
    ids: ["1488477181946-6428a0291777", "1565958011703-44f9829ba187"],
  },
  {
    keywords: ["peanut chikki", "chikki", "cheesecake", "red velvet", "pastry", "waffle", "churros"],
    ids: ["1563729784474-d77dbb933a9e", "1565958011703-44f9829ba187", "1551024506-0bccd828d307"],
  },

  // Western / Mock cuisines
  {
    keywords: ["pizza", "margherita", "pepperoni", "garlic bread"],
    ids: ["1565299624946-b28f40a0ae38", "1574071318508-1cdbab80d002", "1604382354936-07c5d9983bd3"],
  },
  {
    keywords: ["pasta", "alfredo", "arrabbiata", "lasagna"],
    ids: ["1621996346565-e3dbc646d9a9", "1473093295043-cdd812d0e601"],
  },
  {
    keywords: ["burger", "fries", "nuggets"],
    ids: ["1568901346375-23c9450c58cd", "1550547660-d9450f859349", "1571091718767-18b5b1457add", "1565299507177-b0ac66763828"],
  },
  {
    keywords: ["taco", "quesadilla", "nachos", "guacamole"],
    ids: ["1565299585323-38d6b0865b47", "1551504734-5ee1c4a1479b", "1613514785940-daed07799d9b"],
  },
  {
    keywords: ["coffee", "chai", "tea", "lassi", "juice", "mojito", "soda", "shake", "frappe"],
    ids: ["1544145945-f90425340c7e", "1497515114629-f71d768fd07c", "1544787219-7f47ccb76574"],
  },
];

function pickNonRepeating(
  candidates: string[],
  fallbackPool: string[],
  seed: number,
  used?: Set<string>,
): string {
  const combined = used ? [...candidates, ...fallbackPool] : candidates;
  if (combined.length === 0) return LOCAL_FALLBACK_PHOTOS[seed % LOCAL_FALLBACK_PHOTOS.length];

  if (!used) {
    return combined[seed % combined.length];
  }

  // First try the primary cuisine/dish candidates starting from seed
  for (let i = 0; i < candidates.length; i++) {
    const id = candidates[(seed + i) % candidates.length];
    if (!used.has(id)) {
      used.add(id);
      return id;
    }
  }

  // Fall back to the full verified pool so no two cards on screen share the same photo
  for (let i = 0; i < fallbackPool.length; i++) {
    const id = fallbackPool[(seed + i) % fallbackPool.length];
    if (!used.has(id)) {
      used.add(id);
      return id;
    }
  }

  return candidates[seed % candidates.length];
}

function resolveCuisineKey(cuisines?: string[]): string | undefined {
  if (!cuisines?.length) return undefined;
  for (const c of cuisines) {
    const lower = c.toLowerCase().trim();
    const exact = Object.keys(CUISINE_RESTAURANT_IDS).find((k) => k.toLowerCase() === lower);
    if (exact) return exact;
    const partial = Object.keys(CUISINE_RESTAURANT_IDS).find(
      (k) => lower.includes(k.toLowerCase()) || k.toLowerCase().includes(lower),
    );
    if (partial) return partial;
  }
  return undefined;
}

export interface RestaurantImageInput {
  id: string | number;
  name?: string;
  image?: string | null;
  cuisines?: string[];
}

export function getRestaurantImage(
  restaurant: RestaurantImageInput,
  options?: { width?: number; height?: number; used?: Set<string> },
): string {
  const width = options?.width ?? 800;
  const height = options?.height ?? Math.round(width * 0.625);

  if (isRealPhotoUrl(restaurant.image) && !options?.used?.has(restaurant.image)) {
    options?.used?.add(restaurant.image);
    return restaurant.image;
  }

  const cuisineKey = resolveCuisineKey(restaurant.cuisines);
  const seed = numericSeed(restaurant.id);
  const primaryPool = cuisineKey ? CUISINE_RESTAURANT_IDS[cuisineKey] : GENERAL_RESTAURANT_POOL;
  const photoId = pickNonRepeating(primaryPool, GENERAL_RESTAURANT_POOL, seed, options?.used);
  return unsplash(photoId, width, height);
}

export interface DishImageInput {
  id: string | number;
  name?: string;
  category?: string;
  image?: string | null;
  cuisines?: string[];
}

export function getDishImage(
  dish: DishImageInput,
  options?: { width?: number; height?: number; used?: Set<string> },
): string {
  const width = options?.width ?? 480;
  const height = options?.height ?? 480;

  if (isRealPhotoUrl(dish.image) && !options?.used?.has(dish.image)) {
    options?.used?.add(dish.image);
    return dish.image;
  }

  const text = `${dish.name ?? ""} ${dish.category ?? ""}`.toLowerCase();
  const seed = numericSeed(dish.id) + hashString(dish.name ?? "") % 13;

  for (const rule of DISH_KEYWORD_RULES) {
    if (rule.keywords.some((kw) => text.includes(kw))) {
      const photoId = pickNonRepeating(rule.ids, GENERAL_RESTAURANT_POOL, seed, options?.used);
      return unsplash(photoId, width, height);
    }
  }

  const cuisineKey = resolveCuisineKey(dish.cuisines);
  const primaryPool = cuisineKey ? CUISINE_RESTAURANT_IDS[cuisineKey] : GENERAL_RESTAURANT_POOL;
  const photoId = pickNonRepeating(primaryPool, GENERAL_RESTAURANT_POOL, seed, options?.used);
  return unsplash(photoId, width, height);
}

/** Convenience helper for assigning non-repeating photo URLs across a list of restaurants. */
export function buildRestaurantImageMap(
  restaurants: RestaurantImageInput[],
  used: Set<string> = new Set(),
  width = 800,
): Map<string, string> {
  const map = new Map<string, string>();
  for (const r of restaurants) {
    map.set(String(r.id), getRestaurantImage(r, { width, used }));
  }
  return map;
}
