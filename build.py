#!/usr/bin/env python3
"""
build.py — validate data/ and emit docs/recipes.json.
Exits non-zero on any error. Prints a non-fatal overlap report at the end.
"""

from __future__ import annotations
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

try:
    import yaml
except ImportError:
    sys.exit("pyyaml is required: pip install pyyaml")

# ---------------------------------------------------------------------------
# Normalisation — must stay in sync with docs/app.js normalise()
# ---------------------------------------------------------------------------

_QUALIFIERS = frozenset(
    ["fresh", "large", "small", "medium", "good", "quality", "ripe", "freerange"]
)
# Hyphenated qualifiers must be removed as complete phrases before hyphens are split.
_QUALIFIERS_HYPHENATED = frozenset(["free-range"])


def normalise(text: str) -> frozenset[str]:
    """
    Lowercase, strip punctuation, drop qualifier words, naïve singularise.
    Returns a frozenset of tokens.

    Does NOT strip: chopped, tinned, canned, dried, whole — those name distinct
    products sold separately. Use a substitution group to relate them.
    """
    text = text.lower()
    # Remove hyphenated qualifiers as complete phrases before splitting on hyphens.
    for hq in _QUALIFIERS_HYPHENATED:
        text = re.sub(r"\b" + re.escape(hq) + r"\b", " ", text)
    text = re.sub(r"['''\-]", " ", text)       # apostrophes, remaining hyphens → space
    text = re.sub(r"[^a-z0-9 ]", "", text)     # strip remaining punctuation
    tokens = text.split()
    tokens = [t for t in tokens if t not in _QUALIFIERS]
    tokens = [_singularise(t) for t in tokens]
    return frozenset(tokens)


def _singularise(word: str) -> str:
    # Simple English singulariser covering the cases we encounter.
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("oes") and len(word) > 4:
        return word[:-2]        # tomatoes → tomato
    if word.endswith("es") and len(word) > 4 and word[-3] in "sxz":
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def loose_equal(a: str, b: str) -> bool:
    """
    Token-subset match in both directions.
    'parmesan' matches 'parmesan cheese' and vice-versa.
    """
    ta = normalise(a)
    tb = normalise(b)
    return ta <= tb or tb <= ta


# ---------------------------------------------------------------------------
# Ingredient entries — each is either a bare string (name only, no amount) or
# a single-key mapping {name: amount}, e.g. `- guanciale: 150g`.
# ---------------------------------------------------------------------------

def ingredient_name(entry) -> str:
    if isinstance(entry, dict):
        return str(next(iter(entry)))
    return str(entry)


def ingredient_amount(entry) -> str | None:
    if isinstance(entry, dict):
        value = next(iter(entry.values()))
        return str(value) if value is not None else None
    return None


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

ROOT = Path(__file__).parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"


def load_kitchen() -> dict:
    path = DATA / "kitchen.yaml"
    if not path.exists():
        sys.exit(f"ERROR: {path} not found")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_recipes() -> list[dict]:
    recipe_dir = DATA / "recipes"
    if not recipe_dir.exists():
        sys.exit(f"ERROR: {recipe_dir} not found")
    recipes = []
    for path in sorted(recipe_dir.glob("*.yaml")):
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        data["_id"] = path.stem
        data["_path"] = str(path)
        recipes.append(data)
    return recipes


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

class ValidationError(Exception):
    pass


def collect_errors(errors: list[str], msg: str) -> None:
    errors.append(msg)


def check_pantry_breadth(
    pantry: list[str],
    all_recipe_ingredients: list[str],
    errors: list[str],
) -> None:
    """
    A pantry entry is 'broader' than a recipe ingredient if:
      - it loose-matches the ingredient, AND
      - it has FEWER tokens (less specific wording).
    Narrower or equal specificity (dried oregano matching oregano) is fine.
    Report against kitchen.yaml, not against a specific recipe.
    """
    for entry in pantry:
        entry_tokens = normalise(entry)
        for ing in all_recipe_ingredients:
            ing_tokens = normalise(ing)
            if loose_equal(entry, ing) and len(entry_tokens) < len(ing_tokens):
                errors.append(
                    f"kitchen.yaml pantry: '{entry}' is broader than recipe ingredient "
                    f"'{ing}' (fewer tokens: {sorted(entry_tokens)} vs {sorted(ing_tokens)}). "
                    f"A pantry entry that broad would silently mark every '{ing}'-like "
                    f"ingredient as present. Make it more specific or use a substitution group."
                )


# ---------------------------------------------------------------------------
# Complexity definitions
# ---------------------------------------------------------------------------
# Complexity measures how much a dish can punish inattention — NOT how long it
# takes or how many ingredients it has. The field is display and filtering only;
# it must not enter the ranking score.
#
# 1 — forgiving. Largely unattended, or no step that can fail. You could take a
#     phone call in the middle and the dish would survive. Ribollita is a 1
#     despite taking 75 minutes.
#
# 2 — attentive. Timing or seasoning judgement matters, and a mistake shows in
#     the result but is usually recoverable. Most braises and soups live here.
#
# 3 — unforgiving. At least one step where a lapse of a few seconds ruins it
#     outright, with no recovery. Carbonara is a 3 despite taking 25 minutes —
#     the egg scrambles and the dish is gone.
#
# The real failure mode is everything drifting to 2. Be specific.

_COMPLEXITY_DEFINITIONS = """\
  1 = forgiving: largely unattended; a phone call mid-cook wouldn't ruin it.
  2 = attentive: timing or seasoning judgement matters; mistakes show but are usually recoverable.
  3 = unforgiving: at least one step where seconds matter and failure is unrecoverable."""


def validate_recipe(recipe: dict, pantry: list[str], errors: list[str]) -> None:
    name = recipe.get("name", recipe["_id"])
    path = recipe["_path"]

    # --- Time and complexity fields ---
    prep = recipe.get("prep_minutes")
    cook = recipe.get("cook_minutes")
    comp = recipe.get("complexity")

    if prep is None:
        errors.append(
            f"{path}: '{name}' is missing prep_minutes (required, integer > 0)."
        )
    elif not isinstance(prep, int) or isinstance(prep, bool) or prep <= 0:
        errors.append(
            f"{path}: '{name}' — prep_minutes must be an integer greater than zero, got {prep!r}."
        )

    if cook is None:
        errors.append(
            f"{path}: '{name}' is missing cook_minutes (required, integer >= 0; zero for no-cook dishes)."
        )
    elif not isinstance(cook, int) or isinstance(cook, bool) or cook < 0:
        errors.append(
            f"{path}: '{name}' — cook_minutes must be an integer of zero or more, got {cook!r}."
        )

    if comp is None:
        errors.append(
            f"{path}: '{name}' is missing complexity (required, exactly 1, 2, or 3).\n"
            f"{_COMPLEXITY_DEFINITIONS}"
        )
    elif comp not in (1, 2, 3):
        errors.append(
            f"{path}: '{name}' — complexity {comp!r} is not valid. Must be exactly 1, 2, or 3.\n"
            f"{_COMPLEXITY_DEFINITIONS}\n"
            f"  The real failure mode is everything drifting to 2 — be specific about which applies."
        )

    # --- Servings field ---
    servings = recipe.get("servings")
    if servings is None:
        errors.append(
            f"{path}: '{name}' is missing servings (required, integer > 0)."
        )
    elif not isinstance(servings, int) or isinstance(servings, bool) or servings <= 0:
        errors.append(
            f"{path}: '{name}' — servings must be an integer greater than zero, got {servings!r}."
        )

    # --- Method field ---
    method = recipe.get("method")
    if not method:
        errors.append(
            f"{path}: '{name}' is missing method (required: a YAML list of at least 2 steps)."
        )
    elif not isinstance(method, list) or len(method) < 2:
        errors.append(
            f"{path}: '{name}' — method must be a list of at least 2 steps, got "
            f"{len(method) if isinstance(method, list) else type(method).__name__!r}."
        )
    else:
        for i, step in enumerate(method, 1):
            if not isinstance(step, str) or not step.strip():
                errors.append(
                    f"{path}: '{name}' — method step {i} must be a non-empty string."
                )

    ings = recipe.get("ingredients", {})
    core_entries = ings.get("core") or []
    supporting_entries = ings.get("supporting") or []
    pantry_entries = ings.get("pantry") or []

    core = [ingredient_name(e) for e in core_entries]
    supporting = [ingredient_name(e) for e in supporting_entries]
    pantry_ings = [ingredient_name(e) for e in pantry_entries]

    # Every ingredient entry must carry an amount
    for tier_name, entries in (
        ("core", core_entries),
        ("supporting", supporting_entries),
        ("pantry", pantry_entries),
    ):
        for entry in entries:
            amount = ingredient_amount(entry)
            if not amount or not amount.strip():
                errors.append(
                    f"{path}: '{name}' — {tier_name} ingredient '{ingredient_name(entry)}' "
                    f"is missing an amount (required, e.g. '400g' or 'to taste'). Use the "
                    f"form `- {ingredient_name(entry)}: <amount>`."
                )

    # Must have core ingredients
    if not core:
        errors.append(
            f"{path}: '{name}' has no core ingredients. Every dish must have at least "
            f"one core ingredient — the thing whose absence makes it a different dish."
        )

    # No ingredient in both core and supporting
    for s in supporting:
        for c in core:
            if loose_equal(s, c):
                errors.append(
                    f"{path}: '{name}' — '{s}' appears in both core and supporting. "
                    f"An ingredient can only be in one tier."
                )

    # No core ingredient covered by a pantry staple
    for c in core:
        for p in pantry:
            if loose_equal(c, p):
                errors.append(
                    f"{path}: '{name}' — core ingredient '{c}' is matched by pantry "
                    f"staple '{p}'. Pantry staples are assumed always-present, so '{c}' "
                    f"would never gate the recipe. Move it to the pantry section of the "
                    f"recipe, or remove '{p}' from kitchen.yaml pantry."
                )


def validate_substitution_groups(
    groups: list[dict],
    errors: list[str],
) -> dict[str, str]:
    """
    Returns a mapping from normalised member token-set (as frozenset) → group name,
    for use by parity checks. Errors if a member appears in two groups.
    """
    # Map from normalised frozenset → (group_name, original_string).
    # Use loose_equal for collision detection so "parmesan" and "parmesan cheese"
    # are treated as the same entry.
    seen: list[tuple[frozenset, str, str]] = []  # (tokens, group_name, raw_string)
    result: dict[frozenset, str] = {}
    for group_def in groups:
        gname = group_def.get("group", "unnamed")
        members = group_def.get("members") or []
        for m in members:
            key = normalise(m)
            collision = next(
                ((sk, sg, sr) for sk, sg, sr in seen if loose_equal(m, sr)),
                None,
            )
            if collision:
                sk, sg, sr = collision
                errors.append(
                    f"kitchen.yaml substitutions: '{m}' (normalised: {sorted(key)}) "
                    f"loose-matches '{sr}' already in group '{sg}', conflicting with group '{gname}'. "
                    f"Substitution must be unambiguous — an ingredient in two groups "
                    f"makes it impossible to determine which substitutes apply."
                )
            else:
                seen.append((key, gname, m))
                result[key] = gname
    return result


def check_duplicate_names(recipes: list[dict], errors: list[str]) -> None:
    seen: dict[str, str] = {}
    for r in recipes:
        name = r.get("name", "")
        if name in seen:
            errors.append(
                f"Duplicate dish name '{name}' in {r['_path']} and {seen[name]}. "
                f"Each dish must have a unique name."
            )
        else:
            seen[name] = r["_path"]


# ---------------------------------------------------------------------------
# Main validation + build
# ---------------------------------------------------------------------------

def build() -> None:
    errors: list[str] = []

    kitchen = load_kitchen()
    pantry: list[str] = kitchen.get("pantry") or []
    sub_groups: list[dict] = kitchen.get("substitutions") or []

    recipes = load_recipes()

    # Collect all recipe ingredients (core + supporting) for breadth check
    all_recipe_ings: list[str] = []
    for r in recipes:
        ings = r.get("ingredients", {})
        all_recipe_ings.extend(ingredient_name(e) for e in (ings.get("core") or []))
        all_recipe_ings.extend(ingredient_name(e) for e in (ings.get("supporting") or []))

    # --- Pantry breadth check (reported against kitchen.yaml, not recipes) ---
    check_pantry_breadth(pantry, all_recipe_ings, errors)

    # --- Substitution group consistency ---
    validate_substitution_groups(sub_groups, errors)

    # --- Duplicate names ---
    check_duplicate_names(recipes, errors)

    # --- Per-recipe validation ---
    for r in recipes:
        validate_recipe(r, pantry, errors)

    if errors:
        print("\nBUILD ERRORS — refusing to emit recipes.json:\n", file=sys.stderr)
        for e in errors:
            print(f"  • {e}\n", file=sys.stderr)
        sys.exit(1)

    # --- Emit JSON ---
    DOCS.mkdir(exist_ok=True)

    def emit_ingredients(ings: dict) -> dict:
        return {
            tier: [
                {"name": ingredient_name(e), "amount": ingredient_amount(e)}
                for e in (ings.get(tier) or [])
            ]
            for tier in ("core", "supporting", "pantry")
        }

    output = {
        "pantry": pantry,
        "substitutions": sub_groups,
        "recipes": [
            {
                "id": r["_id"],
                "name": r["name"],
                "teaches": r.get("teaches", ""),
                "method": r.get("method", []),
                "prep_minutes": r.get("prep_minutes"),
                "cook_minutes": r.get("cook_minutes"),
                "complexity": r.get("complexity"),
                "servings": r.get("servings"),
                "ingredients": emit_ingredients(r.get("ingredients", {})),
            }
            for r in recipes
        ],
    }
    out_path = DOCS / "recipes.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"OK — wrote {out_path} ({len(recipes)} recipes)")

    # --- Non-fatal overlap report ---
    _overlap_report(recipes)


def _overlap_report(recipes: list[dict]) -> None:
    from collections import Counter
    core_counts: Counter = Counter()
    for r in recipes:
        for ing in (r.get("ingredients", {}).get("core") or []):
            core_counts[_singularise(ingredient_name(ing).lower())] += 1

    distinct = len(core_counts)
    solo = sum(1 for v in core_counts.values() if v == 1)
    print(f"\nLibrary report: {distinct} distinct core ingredients across {len(recipes)} recipes")
    if distinct > 0 and solo / distinct > 0.7:
        print(
            f"  WARNING: {solo}/{distinct} core ingredients appear in only one dish. "
            f"A fridge with little overlap will rarely unlock multiple recipes at once. "
            f"Consider sharing more core ingredients across dishes."
        )
    else:
        shared = distinct - solo
        print(f"  {shared}/{distinct} core ingredients are shared across 2+ dishes — good overlap.")


if __name__ == "__main__":
    build()
