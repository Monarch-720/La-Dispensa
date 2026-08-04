"""Validate the recipe library and emit docs/recipes.json for the site.

Run:  python build.py            (build, fail loudly on any error)
      python build.py --check    (validate only, write nothing)

The site is dumb on purpose: it reads one JSON file and does no validation of
its own. Everything that could be wrong with the data is caught here.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).parent
KITCHEN = ROOT / "data" / "kitchen.yaml"
RECIPE_DIR = ROOT / "data" / "recipes"
OUTPUT = ROOT / "docs" / "recipes.json"

# Words stripped before comparing ingredient names, so that "fresh rosemary"
# and "rosemary" are the same thing to the matcher.
#
# Only qualifiers belong here — words that never change what you'd put in the
# basket. Words that name a DIFFERENT PRODUCT must not be stripped: "chopped
# tomatoes", "tinned tomatoes" and "plum tomatoes" are three things you buy
# separately, and collapsing them all to "tomato" makes any one of them a
# wildcard that silently satisfies the other two. Use substitution groups in
# kitchen.yaml to relate them instead — that keeps the swap visible.
NOISE = {
    "fresh", "large", "small", "medium", "good", "quality", "ripe", "free-range",
}


def normalise(raw: str) -> str:
    """Lowercase, drop descriptors, singularise. Must mirror normalise() in app.js."""
    text = str(raw).lower().strip()
    for ch in ".,()":
        text = text.replace(ch, " ")
    words = [w for w in text.split() if w and w not in NOISE]

    out = []
    for w in words:
        if w.endswith("ies") and len(w) > 4:
            out.append(w[:-3] + "y")
        elif w.endswith("oes") and len(w) > 4:
            out.append(w[:-2])
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            out.append(w[:-1])
        else:
            out.append(w)
    return " ".join(out)


def loose_equal(a: str, b: str) -> bool:
    """Token-subset match. Must mirror looseEqual() in app.js.

    "parmesan" satisfies "parmesan cheese", because every token of the shorter
    name appears in the longer one. This is deliberately generous, which is
    exactly why a one-word pantry entry like "tomato" is dangerous: it is a
    subset of every tomato product in the library. check_pantry_precision()
    below refuses to build when that happens.
    """
    if a == b:
        return True
    at, bt = a.split(), b.split()
    longer, shorter = (at, bt) if len(at) >= len(bt) else (bt, at)
    return bool(shorter) and all(t in longer for t in shorter)


class ValidationError(Exception):
    """Raised when the library is not fit to build."""


@dataclass
class SubGroup:
    name: str
    items: list[str]

    @property
    def keys(self) -> list[str]:
        return [normalise(i) for i in self.items]


@dataclass
class Kitchen:
    pantry: list[str] = field(default_factory=list)
    substitutions: list[SubGroup] = field(default_factory=list)

    @property
    def pantry_keys(self) -> set[str]:
        return {normalise(p) for p in self.pantry}

    def group_index(self) -> dict[str, int]:
        """normalised ingredient -> group number."""
        index: dict[str, int] = {}
        for n, group in enumerate(self.substitutions):
            for key in group.keys:
                index[key] = n
        return index

    def validate(self) -> None:
        if not self.pantry:
            raise ValidationError("kitchen.yaml: pantry is empty")

        seen: dict[str, str] = {}
        for group in self.substitutions:
            if len(group.items) < 2:
                raise ValidationError(
                    f"substitution group '{group.name}' needs at least two items"
                )
            for key, original in zip(group.keys, group.items):
                if key in seen and seen[key] != group.name:
                    raise ValidationError(
                        f"'{original}' appears in two substitution groups "
                        f"('{seen[key]}' and '{group.name}'). An ingredient may "
                        f"only belong to one, or substitution stops being transitive."
                    )
                seen[key] = group.name


@dataclass
class Recipe:
    slug: str
    name: str
    family: str
    region: str
    minutes: int
    core: list[str]
    supporting: list[str]
    teaches: str

    def validate(self, kitchen: Kitchen) -> None:
        where = f"{self.slug}.yaml"

        if not self.name:
            raise ValidationError(f"{where}: missing name")
        if not self.core:
            raise ValidationError(
                f"{where}: no core ingredients. Every dish must name at least "
                f"one thing it cannot exist without."
            )
        if self.minutes <= 0:
            raise ValidationError(f"{where}: minutes must be a positive number")

        core_keys = [normalise(c) for c in self.core]
        supp_keys = [normalise(s) for s in self.supporting]

        dupes = {k for k in core_keys if core_keys.count(k) > 1}
        if dupes:
            raise ValidationError(f"{where}: '{sorted(dupes)[0]}' listed twice in core")

        overlap = set(core_keys) & set(supp_keys)
        if overlap:
            raise ValidationError(
                f"{where}: '{sorted(overlap)[0]}' is both core and supporting. "
                f"Decide whether the dish survives without it."
            )

        in_pantry = [
            c for c in core_keys
            if any(loose_equal(c, p) for p in kitchen.pantry_keys)
        ]
        if in_pantry:
            raise ValidationError(
                f"{where}: '{sorted(in_pantry)[0]}' is covered by a pantry staple, "
                f"so listing it as core inflates the dish's difficulty. Remove it."
            )

    def to_dict(self) -> dict:
        return {
            "id": self.slug,
            "name": self.name,
            "family": self.family,
            "region": self.region,
            "minutes": self.minutes,
            "core": self.core,
            "supporting": self.supporting,
            "teaches": " ".join(self.teaches.split()),
        }


def load_kitchen(path: Path = KITCHEN) -> Kitchen:
    if not path.exists():
        raise ValidationError(f"missing {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    kitchen = Kitchen(
        pantry=raw.get("pantry", []),
        substitutions=[
            SubGroup(name=g.get("name", "unnamed"), items=g.get("items", []))
            for g in raw.get("substitutions", [])
        ],
    )
    kitchen.validate()
    return kitchen


def load_recipe(path: Path) -> Recipe:
    raw = yaml.safe_load(path.read_text()) or {}
    return Recipe(
        slug=path.stem,
        name=raw.get("name", ""),
        family=raw.get("family", "Uncategorised"),
        region=raw.get("region", "—"),
        minutes=int(raw.get("minutes", 0) or 0),
        core=raw.get("core", []) or [],
        supporting=raw.get("supporting", []) or [],
        teaches=raw.get("teaches", "") or "",
    )


def check_pantry_precision(kitchen: Kitchen, recipes: list[Recipe]) -> None:
    """Refuse pantry entries broad enough to satisfy several distinct ingredients.

    The site matches loosely, so a pantry entry of "tomato" quietly marks plum
    tomatoes, chopped tomatoes and cherry tomatoes all present, forever. The
    cook is then told a dish is ready when it isn't. Being specific in the
    pantry and relating products through substitution groups keeps the swap
    visible on the card instead of hiding it.
    """
    vocabulary: dict[str, str] = {}
    for recipe in recipes:
        for ing in list(recipe.core) + list(recipe.supporting):
            vocabulary.setdefault(normalise(ing), ing)

    for staple in kitchen.pantry:
        key = normalise(staple)
        # Only a pantry entry that is BROADER than the ingredient it matches is
        # a problem. Fewer tokens means less specific: "tomato" covering "plum
        # tomato" is a wildcard, while "dried oregano" covering "oregano" is
        # simply a more precise description of the same jar, which is fine.
        hits = sorted(
            original for norm_key, original in vocabulary.items()
            if norm_key != key
            and loose_equal(key, norm_key)
            and len(key.split()) < len(norm_key.split())
        )
        if hits:
            raise ValidationError(
                f"kitchen.yaml: pantry entry '{staple}' is broader than the "
                f"ingredients it would satisfy ({', '.join(repr(h) for h in hits)}), "
                f"so those dishes would always read as ready. Name the specific "
                f"product you keep, and link the others with a substitution group."
            )


def load_library(recipe_dir: Path = RECIPE_DIR, kitchen: Kitchen | None = None):
    kitchen = kitchen or load_kitchen()
    paths = sorted(recipe_dir.glob("*.yaml"))
    if not paths:
        raise ValidationError(f"no recipes found in {recipe_dir}")

    recipes = [load_recipe(p) for p in paths]

    # Pantry breadth is checked first: a wildcard staple would otherwise surface
    # as a confusing complaint about whichever recipe happens to sort first,
    # blaming the dish for a fault in kitchen.yaml.
    check_pantry_precision(kitchen, recipes)

    names: dict[str, str] = {}
    for recipe in recipes:
        recipe.validate(kitchen)
        key = normalise(recipe.name)
        if key in names:
            raise ValidationError(
                f"{recipe.slug}.yaml duplicates the name in {names[key]}.yaml"
            )
        names[key] = recipe.slug

    return kitchen, recipes


def report(kitchen: Kitchen, recipes: list[Recipe]) -> None:
    """Non-fatal observations worth knowing as the library grows."""
    counts: dict[str, int] = {}
    for r in recipes:
        for ing in r.core:
            counts[normalise(ing)] = counts.get(normalise(ing), 0) + 1

    orphans = [k for k, n in sorted(counts.items()) if n == 1]
    families = sorted({r.family for r in recipes})

    print(f"  families : {', '.join(families)}")
    print(f"  core vocabulary : {len(counts)} distinct ingredients")
    if len(orphans) > len(counts) * 0.7:
        print(
            f"  note: {len(orphans)} core ingredients appear in only one dish. "
            f"A library with little overlap will rarely match a real fridge."
        )


def build(check_only: bool = False) -> int:
    try:
        kitchen, recipes = load_library()
    except ValidationError as err:
        print(f"FAIL  {err}", file=sys.stderr)
        return 1

    print(f"OK    {len(recipes)} recipes validated")
    report(kitchen, recipes)

    if check_only:
        return 0

    payload = {
        "pantry": kitchen.pantry,
        "substitutions": [g.items for g in kitchen.substitutions],
        "recipes": [r.to_dict() for r in recipes],
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    print(f"      wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args()
    sys.exit(build(check_only=args.check))
