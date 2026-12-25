import type { Allergen, DietaryPreference, OrderStatus, SpiceLevel } from "@/types";

export const APP_NAME = "Twiggy";
export const AI_NAME = "Genie";
export const TAGLINE = "Your cravings. Your AI. Your choice.";
export const APPROVAL_THRESHOLD = 2000;

export const DIETARY_OPTIONS: { value: DietaryPreference; label: string; description: string }[] = [
  { value: "vegetarian", label: "Vegetarian", description: "No meat, fish or eggs" },
  { value: "non-vegetarian", label: "Non-vegetarian", description: "All food types" },
  { value: "jain", label: "Jain", description: "No root vegetables, onion or garlic" },
  { value: "eggetarian", label: "Eggetarian", description: "Vegetarian plus eggs" },
];

export const ALLERGEN_OPTIONS: { value: Allergen; label: string }[] = [
  { value: "peanuts", label: "Peanuts" },
  { value: "dairy", label: "Dairy" },
  { value: "gluten", label: "Gluten" },
  { value: "soy", label: "Soy" },
  { value: "shellfish", label: "Shellfish" },
  { value: "egg", label: "Egg" },
  { value: "tree nuts", label: "Tree nuts" },
  { value: "other", label: "Other" },
];

export const ALLERGEN_LABELS: Record<Allergen, string> = {
  peanuts: "Peanuts",
  dairy: "Dairy",
  gluten: "Gluten",
  soy: "Soy",
  shellfish: "Shellfish",
  egg: "Egg",
  "tree nuts": "Tree nuts",
  other: "Other",
};

export const SPICE_LABELS: Record<SpiceLevel, string> = {
  0: "Mild",
  1: "Medium",
  2: "Spicy",
  3: "Very spicy",
};

export const CUISINES = [
  "North Indian",
  "South Indian",
  "Chinese",
  "Italian",
  "Mexican",
  "Thai",
  "Healthy",
  "Biryani",
  "Burgers",
  "Pizza",
  "Desserts",
  "Beverages",
];

export const SUGGESTED_PROMPTS = [
  "Spicy food under ₹200",
  "Healthy lunch",
  "Jain-friendly meals",
  "High-protein dinner",
  "Something quick under 30 minutes",
];

export const GENIE_STARTERS = [
  "Order something spicy under ₹300 that arrives in 30 minutes. No peanuts. I'm vegetarian.",
  "Find a high-protein dinner under ₹450.",
  "Show me my cart.",
  "Find something cheaper.",
];

export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export const ORDER_FLOW: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

export const CUISINE_EMOJI: Record<string, string> = {
  "North Indian": "🍛",
  "South Indian": "🥘",
  Chinese: "🥡",
  Italian: "🍝",
  Mexican: "🌮",
  Thai: "🍜",
  Healthy: "🥗",
  Biryani: "🍚",
  Burgers: "🍔",
  Pizza: "🍕",
  Desserts: "🍰",
  Beverages: "🥤",
};
