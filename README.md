# La Dispensa

Rank Italian dishes by what's actually in your kitchen. No backend, no API keys,
no accounts, no running costs. Add it to your phone's home screen and open it
standing at the fridge.

---

## The tier model and why it ranks that way

Every ingredient is in exactly one of three tiers:

| Tier | Meaning | Effect on ranking |
|------|---------|-------------------|
| **core** | Remove it and the dish stops existing | Decides whether the dish is cookable at all |
| **supporting** | Changes the dish but you can work around it | Tiebreaker only |
| **pantry** | Assumed always present unless you toggle it off | No effect unless missing |

**Complexity** is a fourth field on each recipe, independent of the three tiers:

| Value | Meaning |
|-------|---------|
| **1 — forgiving** | Largely unattended, or no step that can fail. You could take a phone call in the middle and the dish would survive. Ribollita is a 1 despite taking 75 minutes. |
| **2 — attentive** | Timing or seasoning judgement matters, and a mistake shows in the result but is usually recoverable. Most braises and soups live here. |
| **3 — unforgiving** | At least one step where a lapse of a few seconds ruins it outright, with no recovery. Carbonara is a 3 despite taking 25 minutes — the egg scrambles and the dish is gone. |

**Complexity is independent of time.** A ragù can take three hours and still be a 1 (you ignore it). A cacio e pepe takes fifteen minutes and is a 3 (the cheese clumps if you breathe wrong). If your assignments end up correlating with total minutes, you have assigned them wrong.

**Complexity does not affect ranking.** Core ingredients decide whether a dish is cookable; that is the whole design. Complexity is used only for display and filtering.

**Why not count all ingredients equally?** Because "you have 9 of 11 ingredients"
is useless when the two missing ones are the rice and the saffron in a risotto.
A dish where you have every core ingredient outranks one where you have nine of
eleven but are missing the defining component. `saffron` and `table salt` are not
equally important; the tier model makes that explicit.

**Status tiers** (shown as a badge on each card):

- **Cook it tonight** — all core present, no substitutions needed
- **Cook it — with swaps** — all core present, but one or more via substitution
- **One ingredient away** — exactly one core ingredient missing
- **N short** — two or more core ingredients missing

**Substitutions** are surfaced explicitly ("using pecorino in place of parmesan"),
not silently accepted. A substitution scores slightly below an exact match so
exact-match recipes still rank higher within the same status tier.

---

## Setup

```bash
git clone <your-fork-url>
cd la-dispensa
pip install pyyaml pytest
python build.py          # validates data/, emits docs/recipes.json
python -m pytest -q      # run all tests
```

### Local serving

Opening `index.html` directly from disk **will not work** — `fetch()` is blocked
on `file://` URLs. Serve the `docs/` directory instead:

```bash
python -m http.server 8000 --bind 127.0.0.1 --directory docs
```

Then open `http://127.0.0.1:8000`. The `--bind` flag is required; without it
Python may listen IPv6-only and the browser reports `ERR_ADDRESS_INVALID`.

---

## How to add a dish

Create `data/recipes/<id>.yaml` where `<id>` is a lowercase slug (used as the
recipe's JSON key). The file must include:

```yaml
name: Unique Dish Name
teaches: >
  One or two sentences on the technique this dish drills. Not a method — the
  transferable principle.
ingredients:
  core:
    - arborio rice
    - saffron
  supporting:
    - shallot
  pantry:
    - olive oil
    - table salt
```

Then run `python build.py` to validate and regenerate `docs/recipes.json`.

**Rules for ingredient classification:**

- A `core` ingredient is one whose absence changes the dish into something else.
- A `supporting` ingredient changes the dish but isn't required for it to exist.
- `pantry` ingredients in a recipe are things assumed present (from `kitchen.yaml`)
  that you're explicitly flagging as relevant — they won't affect scoring unless
  the cook has toggled that pantry item off.
- An ingredient cannot appear in both `core` and `supporting`.
- A `core` ingredient cannot match a global pantry staple (it would always be
  satisfied, making it useless as a gate).

---

## Validation rules (build.py)

`python build.py` refuses to emit JSON if any of these are violated:

### 1. No core ingredients
A dish with an empty `core:` list would never be gated on anything — every
recipe would always be "Cook it tonight". Every dish must have at least one
core ingredient.

### 2. Ingredient in both core and supporting
An ingredient can only sit in one tier. Being in both is a contradiction.
Matching uses loose equality, so `egg` and `eggs` are treated as the same
ingredient.

### 3. Core ingredient covered by a pantry staple
If a global pantry staple matches a core ingredient, that core ingredient is
always considered "present" and never gates the recipe. The validator uses the
same loose matching as the site, not exact string equality — so `garlic` in
the pantry would also catch `garlic cloves` as a core ingredient.

### 4. Pantry entry broader than the ingredient it would satisfy
A pantry entry of `tomatoes` (one token) would silently satisfy `tinned tomatoes`,
`chopped tomatoes`, and `plum tomatoes` — making any of them a wildcard for the
others. The rule: a pantry entry must not have *fewer* tokens than the recipe
ingredient it matches. Fewer tokens means less specific.

A *narrower* pantry entry (e.g. `dried oregano` covering a recipe's `oregano`)
is fine and deliberately allowed — it means you have a specific form of the
ingredient.

This check runs **before** per-recipe validation and is reported against
`kitchen.yaml`, not against whichever recipe sorts first.

### 5. Ingredient in two substitution groups
If `parmesan` appeared in both a "hard cheese" group and a "pasta topping" group,
substitution would be non-transitive: `pecorino` substitutes for `parmesan`, and
`parmesan` substitutes for `nutritional yeast`, but `pecorino` does not
substitute for `nutritional yeast`. Each ingredient may appear in at most one
group. The check uses loose matching so `parmesan` and `parmesan cheese` are
treated as the same member.

### 6. Duplicate dish names
Two dishes with the same name would be indistinguishable in the UI. Names must
be unique across the library.

---

## The twin-matcher trap

`normalise()` and `looseEqual()` exist **twice**: once in Python (`build.py`)
and once in JavaScript (`docs/app.js`). If they drift, `python build.py` stays
green while the site silently mismatches ingredients — you get `n/a` or
wrong scores for real ingredients in your cupboard.

`tests/test_parity.py` guards against this by:
1. Extracting both functions from `app.js` using regex
2. Running them under `node` against a shared list of awkward inputs
3. Comparing the outputs to the Python results

The test is skipped if `node` is not on PATH. It exercises the `ies→y`
singulariser, the `oes→o` singulariser, the `free-range` hyphenated qualifier,
and various subset-match pairs that have historically caused drift.

If you change either implementation, run `pytest` before committing.

---

## Deployment (GitHub Pages)

1. Push the repo to GitHub.
2. In repo Settings → Pages, set Source to "Deploy from a branch", branch `main`,
   folder `/docs`.
3. GitHub Pages serves `docs/` as the site root.

`docs/.nojekyll` **must exist** (it is committed). Without it, Pages runs Jekyll,
falls back to the Primer theme, and fails compiling a stylesheet unrelated to
this project.

`docs/recipes.json` is generated but committed — Pages serves the repo as-is
with no build step.

---

## What is deliberately not implemented

**Quantities.** "500g pasta" vs "a handful of pasta" — normalising these across
recipes and a user's cupboard would require a proper unit system and is out of
scope. The app answers "can I cook this?" not "do I have enough?".

**Cross-device sync.** Cupboard state lives in `localStorage`, per device. It
works offline, needs no account, and has no server costs. If you add an
ingredient on your phone, it won't appear on your laptop. This is intentional.

**Method text.** Each recipe has a `teaches` field explaining the core technique,
but no step-by-step method. There are excellent recipe sources for that; this
app answers a different question.

**Quantities of substitutes.** If you're using pecorino instead of parmesan, the
correct amount depends on context. The app surfaces the swap; you calibrate it.

**Dietary filters.** The library is small enough to scan visually, and the tier
ladder shows which ingredients you're missing. Adding filter UI is left to
whoever maintains their own fork.
