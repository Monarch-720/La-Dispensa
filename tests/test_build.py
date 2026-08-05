"""
Tests for build.py: normaliser, loose matching, and every validation rule.
"""
import sys
import os
import textwrap
import tempfile
from pathlib import Path

import pytest
import yaml

# Make sure build.py is importable
sys.path.insert(0, str(Path(__file__).parent.parent))
from build import normalise, loose_equal, check_pantry_breadth, validate_recipe, \
    validate_substitution_groups, check_duplicate_names, _singularise, \
    ingredient_name, ingredient_amount


# ---------------------------------------------------------------------------
# Normaliser
# ---------------------------------------------------------------------------

class TestNormalise:
    def test_lowercase(self):
        assert "parmesan" in normalise("Parmesan")

    def test_strips_qualifiers(self):
        tokens = normalise("fresh large ripe tomato")
        assert "fresh" not in tokens
        assert "large" not in tokens
        assert "ripe" not in tokens
        assert "tomato" in tokens

    def test_preserves_chopped(self):
        tokens = normalise("chopped tomatoes")
        assert "chopped" in tokens

    def test_preserves_tinned(self):
        tokens = normalise("tinned tomatoes")
        assert "tinned" in tokens

    def test_preserves_canned(self):
        tokens = normalise("canned tomatoes")
        assert "canned" in tokens

    def test_preserves_dried(self):
        tokens = normalise("dried oregano")
        assert "dried" in tokens

    def test_preserves_whole(self):
        tokens = normalise("whole black peppercorns")
        assert "whole" in tokens

    def test_singularise_basic(self):
        tokens = normalise("tomatoes")
        assert "tomato" in tokens

    def test_singularise_ies(self):
        tokens = normalise("berries")
        assert "berry" in tokens

    def test_singularise_doesnt_mangle_ss(self):
        tokens = normalise("passata")
        assert "passata" in tokens

    def test_strips_punctuation(self):
        tokens = normalise("free-range eggs")
        # free-range is a hyphenated qualifier removed as a complete phrase
        assert "free" not in tokens
        assert "range" not in tokens
        assert "freerange" not in tokens
        assert "egg" in tokens

    def test_apostrophe_handling(self):
        tokens = normalise("parmesan's rind")
        assert "parmesan" in tokens

    def test_distinct_tinned_vs_chopped_vs_plum(self):
        t1 = normalise("tinned tomatoes")
        t2 = normalise("chopped tomatoes")
        t3 = normalise("plum tomatoes")
        # They must NOT all reduce to the same token set
        assert t1 != t2
        assert t2 != t3
        assert t1 != t3


# ---------------------------------------------------------------------------
# loose_equal
# ---------------------------------------------------------------------------

class TestLooseEqual:
    def test_exact_match(self):
        assert loose_equal("parmesan", "parmesan")

    def test_subset_a_in_b(self):
        assert loose_equal("parmesan", "parmesan cheese")

    def test_subset_b_in_a(self):
        assert loose_equal("parmesan cheese", "parmesan")

    def test_no_match(self):
        assert not loose_equal("parmesan", "pecorino")

    def test_qualifiers_dont_bridge_different_ingredients(self):
        # Stripping 'fresh' from 'fresh basil' yields {basil}, which should NOT
        # match 'flat leaf parsley' — qualifiers must not create false cross-ingredient matches.
        assert not loose_equal("fresh basil", "flat leaf parsley")

    def test_parsley_matches_flat_leaf_parsley(self):
        # Subset matching: {parsley} ⊆ {flat, leaf, parsley} → True by design.
        assert loose_equal("parsley", "flat leaf parsley")

    def test_tinned_vs_plum_no_match(self):
        assert not loose_equal("tinned tomatoes", "plum tomatoes")

    def test_tinned_vs_chopped_no_match(self):
        assert not loose_equal("tinned tomatoes", "chopped tomatoes")

    def test_dried_oregano_matches_oregano(self):
        # dried oregano (more specific) subset-matches oregano (less specific)
        assert loose_equal("dried oregano", "oregano")

    def test_oregano_matches_dried_oregano(self):
        assert loose_equal("oregano", "dried oregano")


# ---------------------------------------------------------------------------
# Validation: pantry breadth
# ---------------------------------------------------------------------------

class TestPantryBreadth:
    def test_broad_entry_flagged(self):
        errors = []
        check_pantry_breadth(
            pantry=["tomatoes"],
            all_recipe_ingredients=["tinned tomatoes"],
            errors=errors,
        )
        assert errors, "Expected error for broad pantry entry 'tomatoes'"
        assert "tomatoes" in errors[0]

    def test_narrow_entry_ok(self):
        errors = []
        check_pantry_breadth(
            pantry=["dried oregano"],
            all_recipe_ingredients=["oregano"],
            errors=errors,
        )
        # dried oregano is MORE specific than oregano, so this is allowed
        assert not errors, f"Unexpected error: {errors}"

    def test_exact_specificity_no_error(self):
        errors = []
        check_pantry_breadth(
            pantry=["olive oil"],
            all_recipe_ingredients=["olive oil"],
            errors=errors,
        )
        assert not errors

    def test_unrelated_pantry_no_error(self):
        errors = []
        check_pantry_breadth(
            pantry=["black pepper"],
            all_recipe_ingredients=["tinned tomatoes"],
            errors=errors,
        )
        assert not errors

    def test_garlic_vs_garlic_cloves(self):
        # 'garlic' (1 token) matching 'garlic cloves' (2 tokens) — garlic is BROADER
        errors = []
        check_pantry_breadth(
            pantry=["garlic"],
            all_recipe_ingredients=["garlic cloves"],
            errors=errors,
        )
        assert errors, "garlic is broader than garlic cloves — should error"


# ---------------------------------------------------------------------------
# Ingredient entry helpers (name/amount)
# ---------------------------------------------------------------------------

class TestIngredientHelpers:
    def test_name_from_bare_string(self):
        assert ingredient_name("guanciale") == "guanciale"

    def test_name_from_dict(self):
        assert ingredient_name({"guanciale": "150g"}) == "guanciale"

    def test_amount_from_bare_string_is_none(self):
        assert ingredient_amount("guanciale") is None

    def test_amount_from_dict(self):
        assert ingredient_amount({"guanciale": "150g"}) == "150g"


# ---------------------------------------------------------------------------
# Validation: per-recipe rules
# ---------------------------------------------------------------------------

def _with_amounts(entries):
    """Wrap bare ingredient-name strings with a placeholder amount so tests that
    aren't exercising amount validation don't trip it. Entries already given as
    {name: amount} dicts pass through unchanged."""
    return [e if isinstance(e, dict) else {e: "1 unit"} for e in entries]


def _make_recipe(name="Test Dish", core=None, supporting=None, pantry_ings=None,
                 recipe_id="test", prep_minutes=15, cook_minutes=30, complexity=2,
                 servings=4, method=None):
    return {
        "name": name,
        "_id": recipe_id,
        "_path": f"data/recipes/{recipe_id}.yaml",
        "prep_minutes": prep_minutes,
        "cook_minutes": cook_minutes,
        "complexity": complexity,
        "servings": servings,
        "method": method if method is not None else ["Step one.", "Step two."],
        "ingredients": {
            "core": _with_amounts(core if core is not None else ["spaghetti", "eggs"]),
            "supporting": _with_amounts(supporting if supporting is not None else []),
            "pantry": _with_amounts(pantry_ings if pantry_ings is not None else []),
        },
    }


class TestValidateRecipe:
    def test_no_core_ingredients_is_error(self):
        recipe = _make_recipe(core=[])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("no core" in e for e in errors)

    def test_ingredient_in_core_and_supporting(self):
        recipe = _make_recipe(core=["eggs"], supporting=["eggs"])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("both core and supporting" in e for e in errors)

    def test_loose_match_core_vs_supporting(self):
        # 'egg' and 'eggs' should be caught as the same thing in both tiers
        recipe = _make_recipe(core=["eggs"], supporting=["egg"])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("both core and supporting" in e for e in errors)

    def test_core_covered_by_pantry_is_error(self):
        recipe = _make_recipe(core=["olive oil"])
        errors = []
        validate_recipe(recipe, pantry=["olive oil"], errors=errors)
        assert any("pantry" in e and "olive oil" in e for e in errors)

    def test_core_covered_by_pantry_loose(self):
        # 'garlic cloves' in core, 'garlic' in pantry — loose match should catch it
        # But wait: 'garlic' is broader than 'garlic cloves', which is itself a
        # breadth-check issue. Test that validate_recipe also catches it via loose_equal.
        recipe = _make_recipe(core=["garlic cloves"])
        errors = []
        validate_recipe(recipe, pantry=["garlic"], errors=errors)
        assert any("pantry" in e for e in errors)

    def test_valid_recipe_no_errors(self):
        recipe = _make_recipe(core=["spaghetti", "eggs"], supporting=["parmesan"])
        errors = []
        validate_recipe(recipe, pantry=["olive oil", "garlic"], errors=errors)
        assert not errors


# ---------------------------------------------------------------------------
# Validation: time and complexity fields
# ---------------------------------------------------------------------------

class TestTimeFields:
    def test_prep_minutes_required(self):
        recipe = _make_recipe()
        del recipe["prep_minutes"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("prep_minutes" in e for e in errors)

    def test_prep_minutes_must_be_positive(self):
        recipe = _make_recipe(prep_minutes=0)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("prep_minutes" in e for e in errors)

    def test_prep_minutes_negative_rejected(self):
        recipe = _make_recipe(prep_minutes=-5)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("prep_minutes" in e for e in errors)

    def test_prep_minutes_valid(self):
        recipe = _make_recipe(prep_minutes=1)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert not any("prep_minutes" in e for e in errors)

    def test_cook_minutes_required(self):
        recipe = _make_recipe()
        del recipe["cook_minutes"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("cook_minutes" in e for e in errors)

    def test_cook_minutes_zero_is_valid(self):
        recipe = _make_recipe(cook_minutes=0)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert not any("cook_minutes" in e for e in errors)

    def test_cook_minutes_negative_rejected(self):
        recipe = _make_recipe(cook_minutes=-10)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("cook_minutes" in e for e in errors)

    def test_complexity_required(self):
        recipe = _make_recipe()
        del recipe["complexity"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("complexity" in e for e in errors)

    def test_complexity_zero_rejected(self):
        recipe = _make_recipe(complexity=0)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("complexity" in e for e in errors)

    def test_complexity_four_rejected(self):
        recipe = _make_recipe(complexity=4)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("complexity" in e for e in errors)

    def test_complexity_float_rejected(self):
        recipe = _make_recipe(complexity=2.5)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("complexity" in e for e in errors)

    def test_complexity_string_rejected(self):
        recipe = _make_recipe(complexity="2")
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("complexity" in e for e in errors)

    def test_complexity_valid_values(self):
        for val in (1, 2, 3):
            recipe = _make_recipe(complexity=val)
            errors = []
            validate_recipe(recipe, pantry=[], errors=errors)
            assert not any("complexity" in e for e in errors), f"complexity={val} should be valid"

    def test_complexity_error_quotes_definitions(self):
        recipe = _make_recipe(complexity=5)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        comp_errors = [e for e in errors if "complexity" in e.lower()]
        assert comp_errors, "Expected a complexity error"
        combined = " ".join(comp_errors)
        assert "forgiving" in combined and "unforgiving" in combined, \
            "Error message must quote complexity definitions"


# ---------------------------------------------------------------------------
# Validation: servings field
# ---------------------------------------------------------------------------

class TestServingsField:
    def test_servings_required(self):
        recipe = _make_recipe()
        del recipe["servings"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("servings" in e for e in errors)

    def test_servings_must_be_positive(self):
        recipe = _make_recipe(servings=0)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("servings" in e for e in errors)

    def test_servings_negative_rejected(self):
        recipe = _make_recipe(servings=-2)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("servings" in e for e in errors)

    def test_servings_float_rejected(self):
        recipe = _make_recipe(servings=2.5)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("servings" in e for e in errors)

    def test_servings_valid(self):
        recipe = _make_recipe(servings=6)
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert not any("servings" in e for e in errors)


# ---------------------------------------------------------------------------
# Validation: ingredient amounts
# ---------------------------------------------------------------------------

class TestIngredientAmounts:
    def test_bare_string_core_ingredient_missing_amount(self):
        recipe = _make_recipe()
        recipe["ingredients"]["core"] = ["spaghetti", "eggs"]  # no amounts
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("missing an amount" in e for e in errors)

    def test_bare_string_supporting_ingredient_missing_amount(self):
        recipe = _make_recipe(supporting=[])
        recipe["ingredients"]["supporting"] = ["parmesan"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("missing an amount" in e and "parmesan" in e for e in errors)

    def test_bare_string_pantry_ingredient_missing_amount(self):
        recipe = _make_recipe(pantry_ings=[])
        recipe["ingredients"]["pantry"] = ["black pepper"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("missing an amount" in e and "black pepper" in e for e in errors)

    def test_empty_string_amount_rejected(self):
        recipe = _make_recipe(core=[{"eggs": ""}])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("missing an amount" in e for e in errors)

    def test_dict_amount_passes(self):
        recipe = _make_recipe(core=[{"spaghetti": "400g"}, {"eggs": "4"}])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert not any("missing an amount" in e for e in errors)


# ---------------------------------------------------------------------------
# Validation: method field
# ---------------------------------------------------------------------------

class TestMethodField:
    def test_method_missing_is_error(self):
        recipe = _make_recipe()
        del recipe["method"]
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("method" in e for e in errors)

    def test_method_single_step_rejected(self):
        recipe = _make_recipe(method=["Only one step."])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("method" in e for e in errors)

    def test_method_empty_step_rejected(self):
        recipe = _make_recipe(method=["Step one.", ""])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert any("method" in e and "step" in e.lower() for e in errors)

    def test_method_valid_passes(self):
        recipe = _make_recipe(method=["Step one.", "Step two.", "Step three."])
        errors = []
        validate_recipe(recipe, pantry=[], errors=errors)
        assert not any("method" in e for e in errors)


# ---------------------------------------------------------------------------
# Validation: substitution groups
# ---------------------------------------------------------------------------

class TestSubstitutionGroups:
    def test_member_in_two_groups_is_error(self):
        groups = [
            {"group": "group_a", "members": ["parmesan", "pecorino"]},
            {"group": "group_b", "members": ["parmesan", "grana padano"]},
        ]
        errors = []
        validate_substitution_groups(groups, errors)
        assert any("group_a" in e and "group_b" in e for e in errors)

    def test_member_in_two_groups_loose(self):
        # 'parmesan cheese' and 'parmesan' normalise the same → should be caught
        groups = [
            {"group": "group_a", "members": ["parmesan cheese"]},
            {"group": "group_b", "members": ["parmesan"]},
        ]
        errors = []
        validate_substitution_groups(groups, errors)
        assert errors

    def test_distinct_groups_no_error(self):
        groups = [
            {"group": "group_a", "members": ["parmesan", "pecorino"]},
            {"group": "group_b", "members": ["chicken stock", "vegetable stock"]},
        ]
        errors = []
        validate_substitution_groups(groups, errors)
        assert not errors


# ---------------------------------------------------------------------------
# Validation: duplicate names
# ---------------------------------------------------------------------------

class TestDuplicateNames:
    def test_duplicate_name_is_error(self):
        recipes = [
            {"name": "Pasta e Fagioli", "_path": "a.yaml"},
            {"name": "Pasta e Fagioli", "_path": "b.yaml"},
        ]
        errors = []
        check_duplicate_names(recipes, errors)
        assert errors

    def test_unique_names_no_error(self):
        recipes = [
            {"name": "Pasta e Fagioli", "_path": "a.yaml"},
            {"name": "Risotto alla Milanese", "_path": "b.yaml"},
        ]
        errors = []
        check_duplicate_names(recipes, errors)
        assert not errors


# ---------------------------------------------------------------------------
# Integration: build against seed data must succeed
# ---------------------------------------------------------------------------

class TestIntegrationBuild:
    def test_seed_data_validates(self, tmp_path):
        """Run build() against the real data directory, writing JSON to tmp_path."""
        import importlib
        import build as build_module

        orig_docs = build_module.DOCS
        build_module.DOCS = tmp_path
        try:
            # Should not raise or call sys.exit
            build_module.build()
        except SystemExit as e:
            pytest.fail(f"build() exited with code {e.code}")
        finally:
            build_module.DOCS = orig_docs

        out = tmp_path / "recipes.json"
        assert out.exists()
        data = json_load(out)
        assert len(data["recipes"]) >= 8, "Expected at least 8 recipes"
        assert data["pantry"]
        assert data["substitutions"]

    def test_output_structure(self, tmp_path):
        import build as build_module
        orig_docs = build_module.DOCS
        build_module.DOCS = tmp_path
        try:
            build_module.build()
        except SystemExit as e:
            pytest.fail(f"build() exited: {e.code}")
        finally:
            build_module.DOCS = orig_docs

        import json
        data = json.loads((tmp_path / "recipes.json").read_text())
        for r in data["recipes"]:
            assert "id" in r
            assert "name" in r
            assert "teaches" in r
            assert "prep_minutes" in r, f"{r['name']} missing prep_minutes"
            assert "cook_minutes" in r, f"{r['name']} missing cook_minutes"
            assert "complexity" in r, f"{r['name']} missing complexity"
            assert r["complexity"] in (1, 2, 3), f"{r['name']} complexity out of range"
            assert r["prep_minutes"] > 0, f"{r['name']} prep_minutes must be > 0"
            assert r["cook_minutes"] >= 0, f"{r['name']} cook_minutes must be >= 0"
            assert "method" in r, f"{r['name']} missing method"
            assert isinstance(r["method"], list), f"{r['name']} method must be a list"
            assert len(r["method"]) >= 2, f"{r['name']} method must have >= 2 steps"
            ings = r["ingredients"]
            assert "core" in ings
            assert len(ings["core"]) >= 1


def json_load(path):
    import json
    return json.loads(path.read_text())
