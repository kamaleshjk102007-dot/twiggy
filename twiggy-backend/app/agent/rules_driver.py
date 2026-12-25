"""Deterministic rules-based provider for offline tests, evals and local demos.

This is NOT a language model. It maps a user message and the tool results of
the current turn to the next tool call or to a final reply using explicit
rules. All commerce and safety work still happens in the shared backend
services via the tool router (same tools as MCP and the LLM providers).

Used when AI_PROVIDER=rules.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from app.agent.providers import LLMResponse, ToolCall
from app.utils.constants import (
    ALLERGEN_LABELS,
    DATASET_CITIES,
    allergen_api_value,
    normalize_allergen,
)

WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

# Cuisine hints are checked in order; more specific cuisines come first.
CUISINE_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("Chinese", ("chinese", "manchurian", "hakka noodles", "momos", "fried rice", "chowmein")),
    ("Biryani", ("biryani",)),
    ("Desserts", ("dessert", "desserts", "sweets", "sweet dish")),
    ("South Indian", ("south indian", "dosa", "idli", "uttapam", "vada", "sambar")),
    ("Seafood", ("seafood", "prawn", "prawns", "fish", "crab")),
    ("Street Food", ("street food", "chaat", "pav bhaji", "bhel", "samosa")),
    ("Healthy", ("healthy", "salad", "quinoa", "sprout")),
    ("North Indian", ("north indian", "paneer", "tandoori", "naan", "dal", "curry")),
]

DISH_KEYWORDS = {
    "paneer", "biryani", "chicken", "mutton", "lamb", "fish", "prawn", "shrimp", "egg", "fried",
    "rice", "curry", "dosa", "idli", "uttapam", "vada", "sambar", "rasam", "noodle", "manchurian",
    "momo", "pizza", "burger", "sandwich", "wrap", "roll", "tikka", "kabab", "kebab", "naan",
    "roti", "paratha", "parotta", "soup", "salad", "bowl", "kulfi", "gulab", "jamun", "brownie",
    "cake", "lassi", "chai", "coffee", "halwa", "jalebi", "pasta", "samosa", "pakora", "chaat",
    "bhaji", "pav", "pulao", "thali", "mushroom", "dal", "chole", "rajma", "chilli", "chili",
    "crispy", "masala", "butter", "korma", "tandoori", "nuggets", "fries",
}

SOFT_LIGHT = (
    "salad", "bowl", "soup", "idli", "dosa", "upma", "poha", "khichdi", "sprout", "grilled",
    "quinoa", "rasam", "fruit", "oats", "appam",
)

GENERIC_WORDS = {
    "something", "anything", "nice", "good", "tasty", "whatever", "surprise", "me", "food", "eat",
    "hungry", "order", "get", "want", "i", "a", "an", "the", "some", "best", "great", "please",
    "recommend", "recommendation", "recommendations", "for", "lunch", "dinner", "breakfast",
    "snack", "meal", "can", "you", "suggest", "option", "options", "like", "would", "to", "have",
    "now", "today", "anything", "stuff", "things",
}

APPROVE_RE = re.compile(
    r"^(yes|yeah|yep|yup|ok|okay|sure|confirm|place|order it|go ahead|proceed|do it|approve|fine|sounds good)\b"
)
EXPLICIT_EXTRA_RE = re.compile(
    r"(approve|approval|extra charge|extra amount|i understand|still (place|order|proceed)|"
    r"go ahead with (the )?extra|charge the extra|above\s*(₹|rs\.?)?\s*\d+|over\s*(₹|rs\.?)?\s*\d+|"
    r"confirm the extra)"
)
RESTAURANT_RE = re.compile(r"\b(?:from|at)\s+([A-Z][A-Za-z0-9&'’.-]*(?:\s+[A-Z0-9][A-Za-z0-9&'’.-]*){0,4})")


# ---------------------------------------------------------------------------
# Message and record helpers
# ---------------------------------------------------------------------------


def _parse_content(content: Any) -> dict:
    if isinstance(content, dict):
        return content
    try:
        data = json.loads(content or "")
        if isinstance(data, dict) and "ok" in data:
            return data
    except (TypeError, ValueError):
        pass
    return {"ok": True, "result": content}


def _records(messages: list[dict], start: int = 1) -> list[dict]:
    """Tool records from messages[start:]. Each has name, args, ok, result/error."""
    pending: dict[str, dict] = {}
    records: list[dict] = []
    for m in messages[start:]:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            for tc in m["tool_calls"]:
                pending[str(tc.get("id"))] = tc
        elif m.get("role") == "tool":
            tc = pending.pop(str(m.get("tool_call_id")), None)
            name = m.get("name") or (tc or {}).get("name") or ""
            args = (tc or {}).get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            data = _parse_content(m.get("content"))
            rec: dict = {"name": name, "args": args, "ok": bool(data.get("ok", True))}
            if rec["ok"]:
                rec["result"] = data.get("result")
            else:
                err = data.get("error") or {}
                rec["code"] = err.get("code")
                rec["message"] = err.get("message")
            records.append(rec)
    return records


def _pending_confirmation(messages: list[dict]) -> dict | None:
    """Latest preview_order result that has not been consumed by a placed order."""
    pending: dict | None = None
    for rec in _records(messages, 0):
        if rec["name"] == "preview_order" and rec["ok"] and isinstance(rec.get("result"), dict):
            if rec["result"].get("confirmationId"):
                pending = rec["result"]
        elif rec["name"] == "place_order":
            if rec["ok"] or rec.get("code") in ("CONFIRMATION_USED", "INVALID_CONFIRMATION"):
                pending = None
    return pending


# ---------------------------------------------------------------------------
# Message parsing
# ---------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def _extract_allergens(low: str) -> list[str]:
    found: list[str] = []
    patterns = [
        r"\bno\s+([a-z\s]{3,30}?)(?:[,.]|$|\s+(?:and|please|i am|i'm|under|that))",
        r"\bwithout\s+([a-z\s]{3,30}?)(?:[,.]|$|\s+(?:and|please|under))",
        r"\ballergic\s+to\s+([a-z\s]{3,30}?)(?:[,.]|$|\s+(?:and|please|under))",
        r"\b([a-z]+)[\s-]free\b",
        r"\bavoid\s+([a-z\s]{3,30}?)(?:[,.]|$|\s+(?:and|please))",
    ]
    for pat in patterns:
        for m in re.finditer(pat, low):
            phrase = m.group(1).strip()
            for w in phrase.split():
                code = normalize_allergen(w)
                if code and code != "other" and code not in found:
                    found.append(code)
            code = normalize_allergen(phrase)
            if code and code != "other" and code not in found:
                found.append(code)
    return found


def _extract_diet(low: str) -> str | None:
    if re.search(r"\bjain\b", low):
        return "jain"
    if re.search(r"\beggetarian\b|\beggitarian\b", low):
        return "eggetarian"
    if re.search(r"(?<!non-)(?<!non )(?<!non-)\bvegetarian\b", low) or re.search(r"\bveg only\b", low):
        return "veg"
    return None


def _extract_budget(low: str) -> int | None:
    nums: list[int] = []
    for m in re.finditer(
        r"(?:under|below|less than|within|budget(?: of| is)?|max(?:imum)?|up ?to|upto)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})(?!\s*(?:min|mins|minutes|km))",
        low,
    ):
        nums.append(int(m.group(1)))
    for m in re.finditer(r"(?:₹|rs\.?|inr)\s*(\d{2,5})", low):
        nums.append(int(m.group(1)))
    nums = [n for n in nums if n >= 20]
    return min(nums) if nums else None


def _extract_eta(low: str) -> int | None:
    m = re.search(r"(?:in|within|under|by|arrive[s]? in|eta)\s*(\d{1,3})\s*(?:-|to)?\s*(?:min|mins|minutes)\b", low)
    if not m:
        return None
    value = int(m.group(1))
    return value if 1 <= value <= 300 else None


def _extract_cuisine(low: str) -> str | None:
    for cuisine, hints in CUISINE_HINTS:
        for hint in hints:
            if re.search(rf"\b{re.escape(hint)}s?\b", low):
                return cuisine
    return None


def _extract_keywords(low: str) -> list[str]:
    out: list[str] = []
    for w in _words(low):
        cand = w if w in DISH_KEYWORDS else (w[:-1] if w.endswith("s") and w[:-1] in DISH_KEYWORDS else None)
        if cand and cand not in out:
            out.append(cand)
    return out


def _extract_restaurant(original: str) -> str | None:
    m = RESTAURANT_RE.search(original)
    if m:
        return m.group(1).strip().rstrip(".,")
    return None


def _num(word: str) -> int | None:
    word = word.lower()
    if word in WORD_NUMBERS:
        return WORD_NUMBERS[word]
    if word.isdigit():
        return int(word)
    return None


def _extract_qty(low: str, keywords: list[str]) -> int:
    for kw in keywords:
        m = re.search(
            rf"\b(two|three|four|five|six|seven|eight|nine|ten|\d{{1,2}})\s+(?:[a-z]+\s+){{0,2}}?{re.escape(kw)}",
            low,
        )
        if m:
            val = _num(m.group(1))
            if val:
                return max(1, min(10, val))
    m = re.search(r"\bfor\s+(two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b", low)
    if m and "for the" not in low:
        val = _num(m.group(1))
        if val:
            return max(1, min(10, val))
    return 1


def parse_message(text: str, profile: dict) -> dict:
    original = text.strip()
    low = original.lower()
    words = set(_words(low))

    allergens = _extract_allergens(low)
    diet = _extract_diet(low)
    budget = _extract_budget(low)
    max_eta = _extract_eta(low)
    cuisine = _extract_cuisine(low)
    keywords = _extract_keywords(low)
    restaurant = _extract_restaurant(original)
    spice_min = spice_max = None
    if re.search(r"\bless spicy\b|\bmilder\b|\bmild\b|\bnot spicy\b", low):
        spice_max = 1
    elif re.search(r"\bvery spicy\b|\bextra spicy\b|\bspiciest\b", low):
        spice_min = 3
    elif re.search(r"\bspicy\b", low):
        spice_min = 2
    soft = [s for s in SOFT_LIGHT if s in low or (s == "light" and "light" in words)]
    if re.search(r"\blight\b|\bhealthy\b", low) and "light" not in soft:
        soft.append("light")

    make_it = re.search(r"\bmake it\s+(two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b", low)
    make_it_two = bool(make_it)
    make_it_qty = _num(make_it.group(1)) if make_it else 2

    remove = bool(re.search(r"\bremove\b|\bdelete\b|\btake out\b", low)) and not re.search(r"\breplace\b|\bswap\b", low)
    replace = bool(re.search(r"\breplace\b|\bswap\b", low))
    cheaper = bool(re.search(r"\bcheaper\b|\bcheapest\b|\bless expensive\b|\blower price\b", low))
    if replace:
        criterion = "cheaper" if cheaper and not re.search(r"\bless spicy\b|\bmilder\b|\bmild\b", low) else "milder"
    elif cheaper:
        criterion = "cheaper"
    else:
        criterion = None

    show_cart = bool(
        re.search(r"\b(show|view|open|see|check)\b.{0,20}\bcart\b", low)
        or low in ("cart", "my cart")
        or "what's in my cart" in low
        or "what is in my cart" in low
    )
    track = bool(re.search(r"\btrack\b", low) or ("where is" in low and "order" in low) or "order status" in low)
    cancel = bool(re.search(r"\bcancel\b", low))
    approve = bool(APPROVE_RE.search(low) or re.search(r"\bplace (the |my )?order\b|\bconfirm (the |my )?order\b|\bgo ahead\b|\bi approve\b", low))
    browse = bool(
        re.match(r"^(show|suggest|recommend|list|what are|whats|what's|give me options)\b", low)
        and not re.search(r"\b(order|add|get me|i want|i'd like|i would like|place)\b", low)
    )

    parsed = {
        "allergens": allergens,
        "diet": diet,
        "budget": budget,
        "max_eta": max_eta,
        "cuisine": cuisine,
        "keywords": keywords,
        "restaurant": restaurant,
        "spice_min": spice_min,
        "spice_max": spice_max,
        "soft": soft,
        "qty": _extract_qty(low, keywords),
        "make_it_two": make_it_two and not show_cart,
        "make_it_qty": max(1, min(10, make_it_qty or 2)),
        "remove": remove,
        "remove_ordinal": _remove_ordinal(low) if remove else None,
        "replace": replace,
        "cheaper": cheaper,
        "criterion": criterion,
        "show_cart": show_cart,
        "track": track and not approve,
        "cancel": cancel,
        "approve": approve and not show_cart,
        "browse": browse,
        "low": low,
    }
    parsed["vague"] = _is_vague(words, parsed)
    return parsed


def _remove_ordinal(low: str) -> int | None:
    mapping = {
        "first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2,
        "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1,
    }
    for word, idx in mapping.items():
        if re.search(rf"\b{word}\b", low):
            return idx
    return None


def _is_vague(words: set[str], parsed: dict) -> bool:
    if (
        parsed["keywords"]
        or parsed["cuisine"]
        or parsed["budget"]
        or parsed["spice_min"] is not None
        or parsed["spice_max"] is not None
        or parsed["soft"]
        or parsed["max_eta"]
        or parsed["restaurant"]
        or parsed["allergens"]
        or parsed["diet"]
    ):
        return False
    leftovers = words - GENERIC_WORDS
    if leftovers:
        return False
    return True


def explicit_extra_approval(text: str) -> bool:
    """True only when the latest user message explicitly approves the extra charge."""
    low = (text or "").strip().lower()
    return bool(EXPLICIT_EXTRA_RE.search(low))


def explicit_order_approval(text: str) -> bool:
    """Recognize a clear approval reply, not a first-time request to order."""
    low = (text or "").strip().lower()
    if not low or re.search(r"\b(no|not|wait|cancel|change|edit|instead)\b", low):
        return False
    return bool(
        re.match(
            r"^(yes|yeah|yep|yup|ok(?:ay)?|sure|confirm(?: the order| it)?|go ahead|proceed|do it|"
            r"sounds good|i approve(?: the order| it)?|approve the order|place (?:it|the order)|order it)\b",
            low,
        )
    )


# ---------------------------------------------------------------------------
# Selection helpers
# ---------------------------------------------------------------------------


def _total_for(price: int, qty: int, fee: int) -> int:
    subtotal = int(price) * int(qty)
    taxes = int(round(subtotal * 0.05))
    discount = min(100, int(round(subtotal * 0.10))) if subtotal >= 600 else 0
    return subtotal + int(fee) + taxes - discount


def _safe_for_local(dish: dict, parsed: dict) -> bool:
    vt = dish.get("vegType")
    if vt is None:
        vt = "veg" if dish.get("isVeg") else "nonveg" if "egg" not in (dish.get("allergens") or []) else "egg"
    lvl = parsed.get("diet")
    if lvl == "veg" and vt != "veg":
        return False
    if lvl == "jain" and not (vt == "veg" and dish.get("isJainFriendly")):
        return False
    if lvl == "eggetarian" and vt not in ("veg", "egg"):
        return False
    forbidden = {allergen_api_value(a) for a in parsed.get("allergens") or []}
    if forbidden and any(a in forbidden for a in (dish.get("allergens") or [])):
        return False
    return True


def _score(dish: dict, keywords: list[str]) -> int:
    if not keywords:
        return 0
    low = (dish.get("name") or "").lower()
    return sum(1 for k in keywords if k in low)


def _matches_keywords(name: str, keywords: list[str]) -> bool:
    if not keywords:
        return False
    return _score({"name": name}, keywords) == len(keywords)


def _select_from_menu(
    menu: dict, parsed: dict, profile: dict, qty: int, *, allow_partial: bool = False
) -> dict | None:
    rest = menu.get("restaurant") or {}
    fee = int(rest.get("deliveryFee") or 19)
    dishes = menu.get("dishes") or []
    keywords = parsed.get("keywords") or []
    soft = parsed.get("soft") or []
    budget = parsed.get("budget")
    profile_budget = profile.get("budget")
    max_eta = parsed.get("max_eta")

    pool: list[dict] = []
    for d in dishes:
        if not _safe_for_local(d, parsed):
            continue
        eta = d.get("deliveryEtaMinutes") or rest.get("etaMinutes") or 0
        if max_eta and eta > max_eta:
            continue
        pool.append(d)

    if keywords:
        # Every requested keyword must appear in the dish name (e.g. "egg fried rice"
        # must not silently match an egg-free fried rice). Partial matches are only
        # allowed as a clearly-labelled last-resort fallback.
        pool_kw = [d for d in pool if _score(d, keywords) == len(keywords)]
        if not pool_kw and allow_partial:
            pool_kw = [d for d in pool if _score(d, keywords) > 0]
    else:
        pool_kw = pool
        if soft:
            soft_match = [
                d for d in pool
                if any(s in (d.get("name") or "").lower() for s in soft)
                or (d.get("category") or "").lower() == "healthy"
            ]
            if soft_match:
                pool_kw = soft_match

    cands = list(pool_kw)
    if budget is not None:
        cands = [d for d in cands if _total_for(d["price"], qty, fee) <= budget]
    if profile_budget:
        within = [d for d in cands if _total_for(d["price"], qty, fee) <= profile_budget]
        if within:
            cands = within

    smin, smax = parsed.get("spice_min"), parsed.get("spice_max")
    if smin is not None or smax is not None:
        def spice_ok(d: dict) -> bool:
            lvl = d.get("spiceLevel", 0)
            if smin is not None and lvl < smin:
                return False
            if smax is not None and lvl > smax:
                return False
            return True

        spicy = [d for d in cands if spice_ok(d)]
        if spicy:
            cands = spicy
        elif smin == 2:
            milder_spicy = [d for d in cands if d.get("spiceLevel", 0) >= 1]
            if milder_spicy:
                cands = milder_spicy

    if not cands:
        return None
    cands.sort(key=lambda d: (-_score(d, keywords), -(d.get("rating") or 0), d.get("price", 0)))
    return cands[0]


def _pick_replacement(menu: dict, target: dict, criterion: str | None, parsed: dict) -> dict | None:
    rest = menu.get("restaurant") or {}
    dishes = menu.get("dishes") or []
    pool = [
        d for d in dishes
        if _safe_for_local(d, parsed)
        and d.get("id") != target.get("dishId")
        and (d.get("name") or "").lower() != (target.get("name") or "").lower()
    ]
    if criterion == "milder":
        lvl = target.get("spiceLevel", 0)
        pool = [d for d in pool if d.get("spiceLevel", 0) < lvl]
    else:
        pool = [d for d in pool if d.get("price", 0) < target.get("price", 0)]
    keywords = parsed.get("keywords") or []
    if keywords:
        kw_pool = [d for d in pool if _score(d, keywords) > 0]
        if kw_pool:
            pool = kw_pool
    if not pool:
        return None
    pool.sort(key=lambda d: (-(d.get("rating") or 0), d.get("price", 0)))
    return pool[0]


def _refusal_text(primary_name: str, reason: str, alt: dict | None, restaurant_name: str) -> str:
    sentence = (reason or "it does not match your dietary needs.").strip()
    if sentence:
        sentence = sentence[0].lower() + sentence[1:]
    if not sentence.endswith("."):
        sentence += "."
    if alt:
        return (
            f"I can't add {primary_name} because {sentence} Instead, how about {alt['name']} from "
            f"{restaurant_name} for ₹{alt['price']} (about {alt.get('deliveryEtaMinutes') or 20} minutes)? "
            "It is safe for your profile. Would you like me to order that?"
        )
    return (
        f"I can't add {primary_name} because {sentence} I didn't find a safe alternative at "
        f"{restaurant_name}. Would you like to try another cuisine or restaurant?"
    )


def _local_block_reason(dish: dict, parsed: dict) -> str:
    if parsed.get("diet"):
        return f"it does not match your {parsed['diet']} preference."
    labels = [ALLERGEN_LABELS.get(a, a) for a in parsed.get("allergens") or []]
    return f"it contains {', '.join(labels)}."


# ---------------------------------------------------------------------------
# Main decision function
# ---------------------------------------------------------------------------


def decide(messages: list[dict], context: dict) -> LLMResponse:
    profile = context.get("profile") or {}
    user_indices = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if not user_indices:
        return _final("How can I help you order today?")
    last_user_idx = user_indices[-1]
    text = messages[last_user_idx].get("content", "")
    parsed = parse_message(text, profile)
    records = _records(messages, last_user_idx + 1)
    pending = _pending_confirmation(messages[: last_user_idx + 1])
    return _route(messages, profile, parsed, text, records, pending)


def _call(messages: list[dict], name: str, arguments: dict) -> LLMResponse:
    n = sum(len(m.get("tool_calls") or []) for m in messages if m.get("role") == "assistant")
    cleaned = {k: v for k, v in arguments.items() if v is not None}
    return LLMResponse(tool_calls=[ToolCall(id=f"call_{n + 1}", name=name, arguments=cleaned)])


def _final(text: str) -> LLMResponse:
    return LLMResponse(content=text)


def _recommendation_filters(parsed: dict) -> dict[str, Any]:
    """Request constraints passed to get_menu so recommendation cards stay relevant."""
    args: dict[str, Any] = {}
    keywords = parsed.get("keywords") or []
    if keywords:
        args["recommendQuery"] = " ".join(keywords)
    if parsed.get("budget") is not None:
        args["recommendBudget"] = parsed["budget"]
        args["recommendQuantity"] = parsed.get("qty") or 1
    if parsed.get("spice_min") is not None:
        args["recommendSpiceMin"] = parsed["spice_min"]
    if parsed.get("spice_max") is not None:
        args["recommendSpiceMax"] = parsed["spice_max"]
    if parsed.get("diet"):
        args["recommendDiet"] = parsed["diet"]
    if parsed.get("allergens"):
        args["recommendAllergens"] = parsed["allergens"]
    return args


def _menu_call(messages: list[dict], restaurant_id: str, parsed: dict, limit: int = 60) -> LLMResponse:
    return _call(
        messages,
        "get_menu",
        {"restaurantId": restaurant_id, "limit": limit, **_recommendation_filters(parsed)},
    )


def _add_call(messages: list[dict], dish_id: str, quantity: int, parsed: dict) -> LLMResponse:
    args: dict[str, Any] = {"dishId": dish_id, "quantity": quantity}
    if parsed.get("budget") is not None:
        args["budgetCap"] = parsed["budget"]
    return _call(messages, "add_to_cart", args)


def _route(
    messages: list[dict],
    profile: dict,
    parsed: dict,
    text: str,
    records: list[dict],
    pending: dict | None,
) -> LLMResponse:
    # ---------- first step of the turn ----------
    if not records:
        if parsed["approve"] and not parsed["track"] and not parsed["cancel"]:
            return _approve_step(messages, parsed, text, pending)
        if parsed["track"]:
            return _call(messages, "track_order", {})
        if parsed["cancel"]:
            return _call(messages, "cancel_order", {})
        if parsed["show_cart"]:
            return _call(messages, "view_cart", {})
        if parsed["make_it_two"] or parsed["remove"] or parsed["replace"] or parsed["cheaper"]:
            return _call(messages, "view_cart", {})
        if parsed["vague"]:
            return _final(
                "Sure — what are you in the mood for? Tell me a cuisine such as Biryani, Chinese or "
                "Desserts, a budget, or how spicy you like it."
            )
        return _start_search(messages, profile, parsed)

    last = records[-1]
    name = last["name"]

    if name == "search_restaurants":
        return _after_search(messages, profile, parsed, records)
    if name == "get_menu":
        return _after_menu(messages, profile, parsed, records, last)
    if name == "add_to_cart":
        return _after_add(messages, profile, parsed, records, last)
    if name == "update_cart_item":
        return _after_update(messages, profile, parsed, records, last)
    if name == "preview_order":
        return _after_preview(records, parsed, profile, last)
    if name == "place_order":
        return _after_place(last)
    if name == "view_cart":
        return _after_view_cart(messages, parsed, records, last)
    if name == "track_order":
        return _after_track(last)
    if name == "cancel_order":
        if last["ok"]:
            return _final((last["result"] or {}).get("summary") or "Your order has been cancelled.")
        return _final(f"I couldn't cancel the order: {last.get('message')}")
    return _final("Sorry, I could not finish that request. Please try again.")


def _approve_step(messages: list[dict], parsed: dict, text: str, pending: dict | None) -> LLMResponse:
    if not pending:
        return _final(
            "There is no order waiting for confirmation right now. Tell me what you would like to eat "
            "and I will prepare a preview for you to approve."
        )
    requires_extra = bool(pending.get("requiresExtraApproval"))
    explicit = explicit_extra_approval(text)
    if requires_extra and not explicit:
        return _final(
            f"The total is ₹{pending.get('total')}, which is above ₹{pending.get('approvalThreshold')}. "
            "I need your explicit approval for the extra charge before I place it. "
            'Reply "I approve the extra charge" to confirm.'
        )
    return _call(
        messages,
        "place_order",
        {
            "confirmationId": pending.get("confirmationId"),
        },
    )


def _start_search(messages: list[dict], profile: dict, parsed: dict) -> LLMResponse:
    args: dict[str, Any] = {
        "city": profile.get("city") or "",
        "openNow": True,
        "sort": "rating",
        "limit": 8,
    }
    if parsed["restaurant"]:
        args["query"] = parsed["restaurant"]
    elif parsed["cuisine"]:
        args["cuisine"] = parsed["cuisine"]
    if parsed["max_eta"]:
        args["maxEta"] = parsed["max_eta"]
    return _call(messages, "search_restaurants", args)


def _retry_search(messages: list[dict], parsed: dict, args: dict, profile: dict) -> LLMResponse | None:
    args = dict(args)
    city = args.get("city") or ""
    in_dataset = city.strip().lower() in {c.lower() for c in DATASET_CITIES}
    if city and not in_dataset:
        args["city"] = ""
        return _call(messages, "search_restaurants", args)
    if args.get("cuisine"):
        args.pop("cuisine")
        return _call(messages, "search_restaurants", args)
    if args.get("query"):
        args.pop("query")
        return _call(messages, "search_restaurants", args)
    if args.get("maxEta"):
        args.pop("maxEta")
        return _call(messages, "search_restaurants", args)
    if city:
        args["city"] = ""
        return _call(messages, "search_restaurants", args)
    return None


def _after_search(messages: list[dict], profile: dict, parsed: dict, records: list[dict]) -> LLMResponse:
    searches = [r for r in records if r["name"] == "search_restaurants"]
    last = searches[-1]
    if not last["ok"]:
        if len(searches) == 1:
            retry = _retry_search(messages, parsed, last["args"], profile)
            if retry:
                return retry
        return _final(f"I couldn't search restaurants right now: {last.get('message')}")

    result = last.get("result") or {}
    if int(result.get("count") or 0) == 0:
        if len(searches) <= 4:
            retry = _retry_search(messages, parsed, last["args"], profile)
            if retry:
                return retry
        where = profile.get("city") or "your city"
        return _final(
            f"I couldn't find open restaurants in {where} matching that right now. "
            "Would you like to try another cuisine, or tell me a different city?"
        )
    restaurants = result.get("restaurants") or []
    if not restaurants:
        return _final("I couldn't find open restaurants for that request. Would you like to try something else?")
    return _menu_call(messages, restaurants[0]["id"], parsed)


def _after_menu(
    messages: list[dict],
    profile: dict,
    parsed: dict,
    records: list[dict],
    last: dict,
) -> LLMResponse:
    searches = [r for r in records if r["name"] == "search_restaurants" and r["ok"]]
    menus = [r for r in records if r["name"] == "get_menu"]

    # Replacement flow (replace / cheaper) calls get_menu for the cart's restaurant
    if not searches and (parsed["replace"] or parsed["cheaper"]):
        return _after_replacement_menu(messages, profile, parsed, records, last)

    if not searches:
        return _final("I lost track of the restaurant search. Please tell me again what you would like to order.")
    restaurants = (searches[-1].get("result") or {}).get("restaurants") or []
    tried = {str(r["args"].get("restaurantId")) for r in menus}
    remaining = [r for r in restaurants if str(r["id"]) not in tried]
    max_menus = 4

    if not last["ok"]:
        if remaining and len(menus) < max_menus:
            return _menu_call(messages, remaining[0]["id"], parsed)
        return _final(f"I couldn't open the menu: {last.get('message')}")

    menu = last.get("result") or {}
    rest = menu.get("restaurant") or {}
    rest_name = rest.get("name") or "the restaurant"
    dishes = menu.get("dishes") or []
    keywords = parsed.get("keywords") or []
    qty = parsed["qty"]

    def next_or_none() -> LLMResponse | None:
        if remaining and len(menus) < max_menus:
            return _menu_call(messages, remaining[0]["id"], parsed)
        return None

    # Dish-safe alternatives within the message's own constraints
    local_safe_dishes = [d for d in dishes if _safe_for_local(d, parsed)]
    blocked_examples = menu.get("blockedExamples") or []
    server_blocked = [b for b in blocked_examples if keywords and _matches_keywords(b.get("name", ""), keywords)]
    local_blocked = [
        d for d in dishes
        if not _safe_for_local(d, parsed) and keywords and _matches_keywords(d.get("name", ""), keywords)
    ]

    dish = _select_from_menu(menu, parsed, profile, qty)

    if dish is not None:
        if parsed["browse"]:
            names = ", ".join(d["name"] for d in sorted(local_safe_dishes, key=lambda d: -(d.get("rating") or 0))[:4])
            return _final(
                f"Here are some options from {rest_name}: {names}. Would you like me to add one to your cart?"
            )
        return _add_call(messages, dish["id"], qty, parsed)

    # No safe dish matched this restaurant's menu
    if server_blocked or local_blocked:
        if local_blocked:
            primary = local_blocked[0]
            reason = _local_block_reason(primary, parsed)
            primary_name = primary.get("name", "that dish")
        else:
            primary = server_blocked[0]
            reason = primary.get("message") or "it is not safe for your profile."
            primary_name = primary.get("name", "that dish")
        alt_pool = sorted(
            [d for d in local_safe_dishes if (d.get("name") or "") != primary_name],
            key=lambda d: -(d.get("rating") or 0),
        )
        alt = alt_pool[0] if alt_pool else None
        return _final(_refusal_text(primary_name, reason, alt, rest_name))

    if keywords or parsed["budget"] is not None or parsed["max_eta"] or parsed["spice_min"] is not None or not dishes:
        nxt = next_or_none()
        if nxt is not None:
            return nxt

    # An explicit budget in the message is a hard limit: never auto-add a dish above it.
    if parsed["budget"] is not None and not keywords:
        what = parsed["cuisine"].lower() if parsed["cuisine"] else "dish"
        if what.endswith("s"):
            what = what[:-1]
        return _final(
            f"I couldn't find a {what} under ₹{parsed['budget']} in {profile.get('city') or 'your city'} "
            "that is safe for your profile. Would you like to increase the budget or try another cuisine?"
        )

    # Last resort for a keyword request with no exact dish anywhere: use a close
    # keyword match only when there are no allergen constraints to confuse. For
    # allergen-restricted users we never auto-add a different dish.
    if keywords and not profile.get("allergens") and not parsed.get("allergens"):
        menus_results = [r["result"] for r in records if r["name"] == "get_menu" and r["ok"]]
        partial: list[dict] = []
        for m in menus_results:
            cand = _select_from_menu(m, parsed, profile, qty, allow_partial=True)
            if cand is not None:
                partial.append(cand)
        if partial:
            partial.sort(key=lambda d: (-_score(d, keywords), -(d.get("rating") or 0), d.get("price", 0)))
            best = partial[0]
            if parsed["browse"]:
                return _final(
                    f"I couldn't find an exact match for {', '.join(keywords)}, but {best['name']} for "
                    f"₹{best['price']} is a safe close option. Would you like me to add it to your cart?"
                )
            return _add_call(messages, best["id"], qty, parsed)

    # Generic fallback: pick the best safe dish from what we saw, or offer it as an alternative
    if local_safe_dishes:
        alt = sorted(local_safe_dishes, key=lambda d: (-(d.get("rating") or 0), d.get("price", 0)))[0]
        if keywords:
            return _final(
                f"I can't add {', '.join(keywords)} — I couldn't find it at an open restaurant in "
                f"{profile.get('city') or 'your city'} that is safe for your profile. A safe option from "
                f"{rest_name} is {alt['name']} for ₹{alt['price']}. Would you like me to order that instead?"
            )
        if parsed["browse"]:
            return _final(
                f"I couldn't find an exact match at {rest_name}, but {alt['name']} for ₹{alt['price']} "
                "is a safe option. Would you like me to add it to your cart?"
            )
        return _add_call(messages, alt["id"], qty, parsed)

    nxt = next_or_none()
    if nxt is not None:
        return nxt
    kw_text = " ".join(keywords) if keywords else "a dish that matches your filters"
    return _final(
        f"I can't add {kw_text} — I couldn't find it at an open restaurant in {profile.get('city') or 'your city'} "
        "that is safe for your profile and budget. Would you like to try another cuisine or increase the budget?"
    )


def _after_replacement_menu(
    messages: list[dict],
    profile: dict,
    parsed: dict,
    records: list[dict],
    last: dict,
) -> LLMResponse:
    vc = _view_cart_result(records)
    if vc is None:
        return _call(messages, "view_cart", {})
    items = vc.get("items") or []
    if not items:
        return _final("Your cart is empty. Tell me what you would like to order and I can suggest something.")
    if not last["ok"]:
        return _final(f"I couldn't open the menu: {last.get('message')}")
    target = _replacement_target(items, parsed)
    menu = last.get("result") or {}
    rest_name = ((menu.get("restaurant") or {}).get("name")) or "the restaurant"
    criterion = parsed.get("criterion") or "milder"
    dish = _pick_replacement(menu, target, criterion, parsed)
    if dish is None:
        what = "milder" if criterion == "milder" else "cheaper"
        return _final(
            f"I couldn't find a {what} safe dish from {rest_name} to replace {target['name']}. "
            "Your cart is unchanged. Would you like me to look at a different restaurant?"
        )
    return _call(messages, "update_cart_item", {"itemId": target["itemId"], "quantity": 0})


def _after_add(messages: list[dict], profile: dict, parsed: dict, records: list[dict], last: dict) -> LLMResponse:
    if last["ok"]:
        return _call(messages, "preview_order", {})
    code = last.get("code")
    if code == "CART_CONFLICT":
        conflicts = [r for r in records if r["name"] == "add_to_cart" and not r["ok"] and r.get("code") == "CART_CONFLICT"]
        if len(conflicts) == 1:
            return _call(messages, "view_cart", {})
        return _final(
            "Your cart already has items from another restaurant and I couldn't clear it automatically. "
            "Please empty your cart and try again."
        )
    if code in ("DIET_VIOLATION", "ALLERGEN_VIOLATION", "ALLERGEN_UNVERIFIED"):
        return _final(f"I can't add that dish because it is not safe for your profile: {last.get('message')}")
    return _final(f"I couldn't add that to your cart: {last.get('message')}")


def _after_update(messages: list[dict], profile: dict, parsed: dict, records: list[dict], last: dict) -> LLMResponse:
    if not last["ok"]:
        return _final(f"I couldn't update your cart: {last.get('message')}")

    # Cart-conflict clearing flow
    conflicts = [r for r in records if r["name"] == "add_to_cart" and not r["ok"] and r.get("code") == "CART_CONFLICT"]
    if conflicts:
        last_conflict_idx = max(
            i for i, r in enumerate(records)
            if r["name"] == "add_to_cart" and not r["ok"] and r.get("code") == "CART_CONFLICT"
        )
        retry_after = any(r["name"] == "add_to_cart" for r in records[last_conflict_idx + 1:])
        if not retry_after:
            cart_items = ((last.get("result") or {}).get("cart") or {}).get("items") or []
            if cart_items:
                return _call(messages, "update_cart_item", {"itemId": cart_items[0]["itemId"], "quantity": 0})
            return _call(messages, "add_to_cart", dict(conflicts[-1]["args"]))

    # Replacement flow: item was removed; now add the replacement dish
    if parsed["replace"] or parsed["cheaper"]:
        vc = _view_cart_result(records)
        menu_recs = [r for r in records if r["name"] == "get_menu" and r["ok"]]
        if vc and menu_recs:
            items = vc.get("items") or []
            target = _replacement_target(items, parsed)
            criterion = parsed.get("criterion") or "milder"
            dish = _pick_replacement(menu_recs[-1]["result"], target, criterion, parsed)
            if dish is not None:
                return _call(
                    messages,
                    "add_to_cart",
                    {"dishId": dish["id"], "quantity": target.get("quantity", 1)},
                )
        return _final("I couldn't find a safe replacement, so I left your cart unchanged.")

    cart = ((last.get("result") or {}).get("cart") or {})
    if not (cart.get("items") or []):
        return _final("Your cart is now empty.")
    return _call(messages, "preview_order", {})


def _skipped_note(records: list[dict], parsed: dict, profile: dict) -> str:
    codes = list(dict.fromkeys((profile.get("allergens") or []) + (parsed.get("allergens") or [])))
    labels: list[str] = []
    for code in codes:
        if code == "other":
            continue
        api = allergen_api_value(code)
        if api not in labels:
            labels.append(api)
    if labels:
        return f"I left out dishes that contain {', '.join(labels)}. "
    return ""


def _after_preview(records: list[dict], parsed: dict, profile: dict, last: dict) -> LLMResponse:
    if not last["ok"]:
        if last.get("code") == "EMPTY_CART":
            return _final("Your cart is empty. Tell me what you would like to order and I will help.")
        if last.get("code") == "ADDRESS_REQUIRED":
            return _final(
                "Add a delivery address in your profile first, then ask me to try again. "
                "I have not placed any order."
            )
        return _final(f"I couldn't prepare the order preview: {last.get('message')}")
    preview = last.get("result") or {}
    items = preview.get("items") or []
    items_text = ", ".join(f"{i['quantity']} × {i['name']}" for i in items)
    total = preview.get("total")
    note = _skipped_note(records, parsed, profile)
    base = (
        f"{items_text} from {preview.get('restaurantName')}. The total is ₹{total} including delivery and taxes, "
        f"delivering to {preview.get('deliveryAddress')} in about {preview.get('etaMinutes')} minutes."
    )
    if preview.get("requiresExtraApproval"):
        return _final(
            note
            + base
            + f" This is above ₹{preview.get('approvalThreshold')}, so I need your explicit approval for the extra "
            'charge. Reply "I approve the extra charge" and I will place the order, or tell me what to change.'
        )
    profile_budget = profile.get("budget")
    if parsed.get("budget") is None and profile_budget and total is not None and total > profile_budget:
        return _final(note + base + f" That is above your default budget of ₹{profile_budget}. Shall I place the order?")
    return _final(note + base + " Shall I place the order?")


def _after_place(last: dict) -> LLMResponse:
    if last["ok"]:
        order = (last.get("result") or {}).get("order") or {}
        return _final(
            f"Order #{order.get('orderNumber')} is placed at {order.get('restaurantName')}. "
            f"Total ₹{(order.get('totals') or {}).get('total')}. "
            f"Estimated arrival in about {order.get('etaMinutes')} minutes. "
            "You can ask me to track it at any time."
        )
    code = last.get("code")
    if code == "EXTRA_APPROVAL_REQUIRED":
        return _final(
            f"{last.get('message')} Reply \"I approve the extra charge\" and I will place the order."
        )
    if code in ("EXPIRED_CONFIRMATION", "CART_CHANGED", "CONFIRMATION_MISMATCH", "INVALID_CONFIRMATION", "CONFIRMATION_USED"):
        return _final(
            f"I couldn't place the order: {last.get('message')} Please ask me to preview the order again."
        )
    return _final(f"I couldn't place the order: {last.get('message')}")


def _after_view_cart(messages: list[dict], parsed: dict, records: list[dict], last: dict) -> LLMResponse:
    if not last["ok"]:
        return _final(f"I couldn't read your cart: {last.get('message')}")
    cart = last.get("result") or {}
    items = cart.get("items") or []
    empty = not items

    # Ordering flow hit a cart conflict: clear the old restaurant's items first
    conflicts = [
        r for r in records
        if r["name"] == "add_to_cart" and not r["ok"] and r.get("code") == "CART_CONFLICT"
    ]
    if conflicts and not (parsed["show_cart"] or parsed["make_it_two"] or parsed["remove"] or parsed["replace"] or parsed["cheaper"]):
        if not items:
            return _call(messages, "add_to_cart", dict(conflicts[-1]["args"]))
        return _call(messages, "update_cart_item", {"itemId": items[0]["itemId"], "quantity": 0})

    if parsed["show_cart"]:
        summary = cart.get("summary") or "Your cart is empty."
        if empty:
            return _final(f"{summary} Tell me what you would like to order and I will find something.")
        return _final(f"{summary} Would you like me to change anything or place the order?")

    if parsed["make_it_two"]:
        if empty:
            return _final(
                "Your cart is empty, so there is nothing to make two of yet. What dish would you like to order?"
            )
        target = items[-1]
        desired = parsed["make_it_qty"]
        if int(target.get("quantity") or 1) == desired:
            return _final(f"{target['name']} is already set to {desired} in your cart. Anything else?")
        return _call(messages, "update_cart_item", {"itemId": target["itemId"], "quantity": desired})

    if parsed["remove"]:
        if empty:
            return _final("Your cart is empty, so there is nothing to remove.")
        target = _find_cart_target(items, parsed)
        if target is None:
            names = ", ".join(i["name"] for i in items)
            return _final(
                f"I couldn't find that item in your cart. You currently have: {names}. Which one should I remove?"
            )
        return _call(messages, "update_cart_item", {"itemId": target["itemId"], "quantity": 0})

    if parsed["replace"] or parsed["cheaper"]:
        if empty:
            if parsed["cheaper"]:
                return _final(
                    "Your cart is empty. Tell me what you would like to order and I will look for a good price."
                )
            return _final(
                "Your cart is empty, so there is nothing to replace yet. What would you like to order?"
            )
        restaurant_id = cart.get("restaurantId")
        if not restaurant_id:
            return _final("I couldn't find the restaurant for your cart items. Please try adding the dish again.")
        return _call(messages, "get_menu", {"restaurantId": restaurant_id, "limit": 60})

    return _final(cart.get("summary") or "Here is your cart.")


def _view_cart_result(records: list[dict]) -> dict | None:
    for r in records:
        if r["name"] == "view_cart" and r["ok"]:
            return r.get("result") or {}
    return None


def _find_cart_target(items: list[dict], parsed: dict) -> dict | None:
    if parsed.get("remove_ordinal") is not None:
        idx = parsed["remove_ordinal"]
        if -len(items) <= idx < len(items):
            return items[idx]
        return None
    keywords = parsed.get("keywords") or []
    if keywords:
        for require_all in (True, False):
            for item in items:
                low = item["name"].lower()
                if require_all and all(k in low for k in keywords):
                    return item
                if not require_all and any(k in low for k in keywords):
                    return item
    return items[-1] if items else None


def _replacement_target(items: list[dict], parsed: dict) -> dict:
    keywords = parsed.get("keywords") or []
    if keywords:
        for require_all in (True, False):
            for item in items:
                low = item["name"].lower()
                if require_all and all(k in low for k in keywords):
                    return item
                if not require_all and any(k in low for k in keywords):
                    return item
    if parsed.get("cheaper") and not parsed.get("replace"):
        return max(items, key=lambda i: i.get("price", 0))
    return items[-1]


def _after_track(last: dict) -> LLMResponse:
    if not last["ok"]:
        if last.get("code") == "NO_ORDERS":
            return _final("You don't have any orders yet. Tell me what you would like to order.")
        return _final(f"I couldn't find that order: {last.get('message')}")
    result = last.get("result") or {}
    order = result.get("order") or {}
    status = (order.get("status") or "").replace("_", " ").lower()
    eta = order.get("etaMinutes")
    text = f"Order #{order.get('orderNumber')} from {order.get('restaurantName')} is {status}."
    if eta:
        text += f" Estimated arrival in about {eta} minutes."
    text += " Courier positions are simulated by the demo order simulator, not real GPS."
    return _final(text)
