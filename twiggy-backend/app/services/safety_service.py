"""Safety guardrails enforced in backend code (not only in prompts).

Rules:
- Diet: veg users never get egg or non-veg; jain users only get Jain-friendly
  dishes; eggetarian users get veg and egg (never meat or seafood); nonveg users
  get everything.
- Allergens: a dish is blocked if its structured allergen list intersects the
  user's allergens. Unknown allergen information is treated conservatively
  (blocked). An "other" allergen cannot be verified, so all dishes are blocked.
- Budget: the caller passes an explicit limit; exceeding it is rejected unless
  the tool caller explicitly marks the budget as a target rather than a cap.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.utils.constants import ALLERGEN_LABELS, normalize_allergens


@dataclass(frozen=True)
class SafetyDecision:
    allowed: bool
    code: str = "OK"
    reason: str = ""


def dietary_check(diet: str, dish_veg_type: str, jain_friendly: bool) -> SafetyDecision:
    """dish_veg_type is the dataset value: veg | egg | nonveg."""
    if diet == "veg":
        if dish_veg_type != "veg":
            return SafetyDecision(False, "DIET_VIOLATION", "This dish is not vegetarian.")
    elif diet == "jain":
        if dish_veg_type != "veg":
            return SafetyDecision(False, "DIET_VIOLATION", "Jain orders must be vegetarian.")
        if not jain_friendly:
            return SafetyDecision(False, "DIET_VIOLATION", "This dish is not verified as Jain-friendly.")
    elif diet == "eggetarian":
        if dish_veg_type not in ("veg", "egg"):
            return SafetyDecision(False, "DIET_VIOLATION", "Eggetarian orders cannot include meat or seafood.")
    elif diet == "nonveg":
        pass
    else:
        # Unknown diet value: be conservative
        return SafetyDecision(False, "DIET_VIOLATION", "Unsupported dietary preference.")
    return SafetyDecision(True)


def allergen_check(profile_allergens: list[str] | None, dish_allergens: list[str] | None) -> SafetyDecision:
    user_allergens = normalize_allergens(profile_allergens)
    if not user_allergens:
        return SafetyDecision(True)

    if "other" in user_allergens:
        return SafetyDecision(
            False,
            "ALLERGEN_UNVERIFIED",
            "We cannot verify dishes against your unlisted allergen. Please contact the restaurant.",
        )

    if dish_allergens is None:
        # Missing allergen data: never assume the dish is safe
        return SafetyDecision(False, "ALLERGEN_UNVERIFIED", "Allergen information is not available for this dish.")

    dish_codes = set(normalize_allergens(dish_allergens))
    conflicts = [a for a in user_allergens if a in dish_codes]
    if conflicts:
        labels = ", ".join(ALLERGEN_LABELS.get(a, a) for a in conflicts)
        return SafetyDecision(False, "ALLERGEN_VIOLATION", f"This dish contains {labels}.")
    return SafetyDecision(True)


def allergen_conflicts(profile_allergens: list[str] | None, dish_allergens: list[str] | None) -> list[str]:
    return [a for a in normalize_allergens(profile_allergens) if a in set(normalize_allergens(dish_allergens or []))]


def full_dish_check(
    *,
    diet: str,
    profile_allergens: list[str] | None,
    dish_veg_type: str,
    dish_jain_friendly: bool,
    dish_allergens: list[str] | None,
) -> SafetyDecision:
    d = dietary_check(diet, dish_veg_type, dish_jain_friendly)
    if not d.allowed:
        return d
    return allergen_check(profile_allergens, dish_allergens)


def budget_check(new_total: int, budget: int | None, *, is_cap: bool = True) -> SafetyDecision:
    if budget is None or not is_cap:
        return SafetyDecision(True)
    if new_total > budget:
        return SafetyDecision(
            False,
            "BUDGET_EXCEEDED",
            f"This would make the order ₹{new_total}, above your budget of ₹{budget}.",
        )
    return SafetyDecision(True)
