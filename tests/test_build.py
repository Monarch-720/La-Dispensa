"""Tests for the recipe library build.

The normalise() tests matter most: app.js has a JavaScript twin of that
function, and if the two drift apart the site silently mismatches ingredients
while every test here still passes. Any change to one must be made to both.
"""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from build import (  # noqa: E402
    Kitchen,
    Recipe,
    SubGroup,
    ValidationError,
    load_library,
    normalise,
)


@pytest.fixture
def kitchen():
    return Kitchen(
        pantry=["olive oil", "salt", "garlic"],
        substitutions=[
            SubGroup("hard cheese", ["parmesan", "pecorino"]),
            SubGroup("risotto rice", ["carnaroli rice", "arborio rice"]),
        ],
    )


def make_recipe(**over):
    base = dict(
        slug="test-dish",
        name="Test Dish",
        family="Soup",
        region="Lazio",
        minutes=30,
        core=["onion"],
        supporting=[],
        teaches="",
    )
    base.update(over)
    return Recipe(**base)


# ---------------------------------------------------------------- normalise

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Parmesan", "parmesan"),
        ("  PLUM TOMATOES  ", "plum tomato"),
        ("fresh rosemary", "rosemary"),
        ("large, ripe onions", "onion"),
        ("anchovies", "anchovy"),
        ("potatoes", "potato"),
        ("free-range eggs", "egg"),
        ("cannellini beans", "cannellini bean"),
    ],
)
def test_normalise(raw, expected):
    assert normalise(raw) == expected


@pytest.mark.parametrize(
    "singular,plural",
    [
        ("pea", "peas"),
        ("egg", "eggs"),
        ("tomato", "tomatoes"),
        ("anchovy", "anchovies"),
        ("borlotti bean", "borlotti beans"),
    ],
)
def test_singular_and_plural_collapse_together(singular, plural):
    """The output need not be a real word — only consistent between forms.
    'couscous' becoming 'couscou' is harmless; 'peas' and 'pea' disagreeing
    is not, because the cupboard and the recipe would stop matching."""
    assert normalise(singular) == normalise(plural)


def test_normalise_leaves_double_s_alone():
    assert normalise("watercress") == "watercress"


def test_normalise_is_idempotent():
    """Running it twice must not strip a second letter."""
    for word in ["tomatoes", "anchovies", "cannellini beans", "fresh sage"]:
        once = normalise(word)
        assert normalise(once) == once


# ---------------------------------------------------------- kitchen rules

def test_ingredient_cannot_span_two_substitution_groups():
    bad = Kitchen(
        pantry=["salt"],
        substitutions=[
            SubGroup("cheese", ["parmesan", "pecorino"]),
            SubGroup("also cheese", ["parmesan", "grana padano"]),
        ],
    )
    with pytest.raises(ValidationError, match="two substitution groups"):
        bad.validate()


def test_substitution_group_needs_two_items():
    bad = Kitchen(pantry=["salt"], substitutions=[SubGroup("lonely", ["parmesan"])])
    with pytest.raises(ValidationError, match="at least two"):
        bad.validate()


def test_group_index_is_symmetric(kitchen):
    index = kitchen.group_index()
    assert index["parmesan"] == index["pecorino"]
    assert index["parmesan"] != index["carnaroli rice"]


# ---------------------------------------------------------- recipe rules

def test_recipe_needs_core(kitchen):
    with pytest.raises(ValidationError, match="no core ingredients"):
        make_recipe(core=[]).validate(kitchen)


def test_core_and_supporting_cannot_overlap(kitchen):
    with pytest.raises(ValidationError, match="both core and supporting"):
        make_recipe(core=["onion"], supporting=["onions"]).validate(kitchen)


def test_pantry_staple_rejected_as_core(kitchen):
    with pytest.raises(ValidationError, match="pantry staple"):
        make_recipe(core=["olive oil", "onion"]).validate(kitchen)


def test_duplicate_core_ingredient_rejected(kitchen):
    with pytest.raises(ValidationError, match="listed twice"):
        make_recipe(core=["onion", "Onions"]).validate(kitchen)


def test_minutes_must_be_positive(kitchen):
    with pytest.raises(ValidationError, match="positive"):
        make_recipe(minutes=0).validate(kitchen)


def test_valid_recipe_passes(kitchen):
    make_recipe(core=["onion", "parmesan"], supporting=["basil"]).validate(kitchen)


# ---------------------------------------------------------- library level

def test_duplicate_names_rejected(tmp_path, kitchen):
    d = tmp_path / "recipes"
    d.mkdir()
    for slug in ("one", "two"):
        (d / f"{slug}.yaml").write_text(
            yaml.safe_dump({"name": "Ribollita", "minutes": 30, "core": ["onion"]})
        )
    with pytest.raises(ValidationError, match="duplicates the name"):
        load_library(d, kitchen)


def test_empty_directory_rejected(tmp_path, kitchen):
    d = tmp_path / "recipes"
    d.mkdir()
    with pytest.raises(ValidationError, match="no recipes found"):
        load_library(d, kitchen)


def test_real_library_is_valid():
    """The shipped library must always build."""
    _, recipes = load_library()
    assert len(recipes) >= 8
    assert all(r.core for r in recipes)


# ------------------------------------------------- loose matching / wildcards

@pytest.mark.parametrize(
    "a,b,expected",
    [
        ("parmesan", "parmesan cheese", True),
        ("tomato", "plum tomato", True),
        ("chopped tomato", "plum tomato", False),
        ("tinned tomato", "chopped tomato", False),
        ("dried oregano", "oregano", True),
        ("onion", "spring onion", True),
        ("sage", "rosemary", False),
    ],
)
def test_loose_equal(a, b, expected):
    from build import loose_equal
    assert loose_equal(a, b) is expected
    assert loose_equal(b, a) is expected, "matching must be symmetric"


def test_product_words_are_not_stripped():
    """These name different things you buy separately, so they must survive."""
    assert normalise("chopped tomatoes") != normalise("plum tomatoes")
    assert normalise("tinned tomatoes") != normalise("chopped tomatoes")
    assert normalise("dried porcini") != normalise("porcini")


def test_qualifiers_are_still_stripped():
    assert normalise("fresh sage") == normalise("sage")
    assert normalise("large free-range eggs") == normalise("eggs")


def _library(tmp_path, core):
    d = tmp_path / "recipes"
    d.mkdir()
    (d / "dish.yaml").write_text(
        yaml.safe_dump({"name": "Dish", "minutes": 30, "core": core})
    )
    return d


def test_broad_pantry_entry_rejected(tmp_path):
    """A one-word staple must not silently cover a specific product."""
    d = _library(tmp_path, ["plum tomatoes"])
    kitchen = Kitchen(pantry=["tomatoes"], substitutions=[])
    with pytest.raises(ValidationError, match="broader than the ingredients"):
        load_library(d, kitchen)


def test_narrower_pantry_entry_allowed(tmp_path):
    """Pantry may be MORE specific than the recipe — that's just precision."""
    d = _library(tmp_path, ["carnaroli rice"])
    kitchen = Kitchen(pantry=["dried oregano"], substitutions=[])
    load_library(d, kitchen)


def test_exact_pantry_match_still_blocks_core(tmp_path):
    d = _library(tmp_path, ["olive oil", "onion"])
    kitchen = Kitchen(pantry=["olive oil"], substitutions=[])
    with pytest.raises(ValidationError, match="covered by a pantry staple"):
        load_library(d, kitchen)
