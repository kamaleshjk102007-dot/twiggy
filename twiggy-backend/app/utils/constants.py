"""Shared constants and normalization helpers for the Twiggy backend."""
from __future__ import annotations

CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
    "coimbatore": (11.0168, 76.9558),
}

DATASET_CITIES: tuple[str, ...] = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")

# Diet preference: public API accepts both the frontend vocabulary and the
# shorter dataset vocabulary. Internally we store canonical values.
DIET_CANONICAL = ("veg", "nonveg", "jain", "eggetarian")

_DIET_ALIASES = {
    "veg": "veg",
    "vegetarian": "veg",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non-vegetarian": "nonveg",
    "non vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
    "jain": "jain",
    "eggetarian": "eggetarian",
    "eggitarian": "eggetarian",
    "eggetarian ": "eggetarian",
}


def normalize_diet(value: str | None, default: str = "nonveg") -> str:
    if not value:
        return default
    key = value.strip().lower().replace("_", "-")
    key = _DIET_ALIASES.get(key, _DIET_ALIASES.get(key.replace("-", ""), None)) or ""
    return key if key in DIET_CANONICAL else default


def diet_api_value(canonical: str) -> str:
    """Frontend vocabulary for dietary preference."""
    if canonical == "veg":
        return "vegetarian"
    if canonical == "nonveg":
        return "non-vegetarian"
    return canonical


# Allergen codes. The dataset uses: dairy, gluten, soy, peanut, tree_nut, egg, shellfish
ALLERGEN_CODES = ("peanut", "tree_nut", "dairy", "gluten", "soy", "shellfish", "egg")

_ALLERGEN_ALIASES = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nuts": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "egg": "egg",
    "eggs": "egg",
    "other": "other",
}

ALLERGEN_LABELS = {
    "peanut": "peanuts",
    "tree_nut": "tree nuts",
    "dairy": "dairy",
    "gluten": "gluten",
    "soy": "soy",
    "shellfish": "shellfish",
    "egg": "egg",
    "other": "other",
}


def normalize_allergen(value: str) -> str | None:
    if not value:
        return None
    key = value.strip().lower().replace("-", "_")
    return _ALLERGEN_ALIASES.get(key)


def normalize_allergens(values: list[str] | tuple[str, ...] | None) -> list[str]:
    out: list[str] = []
    for v in values or []:
        code = normalize_allergen(str(v))
        if code and code not in out:
            out.append(code)
    return out


def allergen_api_value(code: str) -> str:
    """Frontend label key for an allergen code (peanut -> peanuts)."""
    return ALLERGEN_LABELS.get(code, code)


# Dataset spice_level is 0..5. Frontend shows 0..3 (Mild, Medium, Spicy, Very spicy).
def spice_api_value(raw: int) -> int:
    if raw <= 1:
        return 0
    if raw <= 3:
        return 1
    if raw == 4:
        return 2
    return 3


SPICE_LABELS = {0: "Mild", 1: "Medium", 2: "Spicy", 3: "Very spicy"}

# Menu category derivation from dish names (dataset has no category column).
_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Desserts",
        (
            "kulfi", "gulab", "jamun", "rasmalai", "halwa", "brownie", "cake", "cheesecake", "ice cream",
            "payasam", "laddu", "ladoo", "jalebi", "falooda", "tiramisu", "waffle", "churro", "pastry",
            "sweet", "meetha", "rabri", "kheer", "barfi", "baklava", "pudding", "sundae", "gelato",
        ),
    ),
    (
        "Beverages",
        (
            "chai", "coffee", "lassi", "juice", "shake", "soda", "mojito", "tea", "smoothie", "buttermilk",
            "drink", "cooler", "frappe", "mocktail", "lemonade", "chaas", "coconut water", "milkshake",
        ),
    ),
    (
        "Breads",
        ("naan", "roti", "paratha", "parotta", "kulcha", "bhature", "poori", "puri", "bread", "toast", "pav"),
    ),
    (
        "Noodles & Pasta",
        ("noodle", "pasta", "lasagna", "macaroni", "chowmein", "hakka", "spaghetti", "penne", "ravioli"),
    ),
    (
        "Biryani & Rice",
        ("biryani", "pulao", "rice", "pongal", "khichdi", "pulihora", "fried rice", "risotto"),
    ),
    (
        "South Indian",
        ("dosa", "idli", "upma", "uttapam", "vada", "rasam", "sambar", "appam", "pesarattu", "uttapa"),
    ),
    (
        "Fast Food",
        ("pizza", "burger", "sandwich", "wrap", "roll", "momos", "fries", "nugget", "hot dog", "taco", "burrito"),
    ),
    (
        "Starters",
        (
            "tikka", "kebab", "pakora", "samosa", "manchurian", "chilli", "chili", "nachos", "wings", "cutlet",
            "chaat", "bhel", "spring roll", "65", "fry", "crispy", "katsu", "tempura", "paneer popcorn",
        ),
    ),
    (
        "Healthy",
        ("salad", "bowl", "quinoa", "sprout", "smoothie bowl", "oats", "granola", "fruit", "grilled"),
    ),
]


def derive_category(dish_name: str, restaurant_cuisine: str = "") -> str:
    name = dish_name.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        for kw in keywords:
            if kw in name:
                return category
    if restaurant_cuisine in ("Desserts", "Healthy"):
        return restaurant_cuisine
    return "Mains"


CATEGORY_ORDER = [
    "Recommended",
    "Starters",
    "South Indian",
    "Mains",
    "Biryani & Rice",
    "Noodles & Pasta",
    "Fast Food",
    "Breads",
    "Healthy",
    "Desserts",
    "Beverages",
]


def category_sort_key(name: str) -> tuple[int, str]:
    try:
        return (CATEGORY_ORDER.index(name), name)
    except ValueError:
        return (len(CATEGORY_ORDER), name)


def price_for_two(price_band: int) -> int:
    """Typical meal for two, derived from the dataset price_band (1..4)."""
    return {1: 300, 2: 500, 3: 700, 4: 900}.get(price_band, 500)
