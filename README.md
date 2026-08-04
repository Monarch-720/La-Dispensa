# La Dispensa

Rank Italian dishes by what's actually in the kitchen.

No backend, no API keys, no accounts, no running costs. Recipes are YAML in this
repo; a Python script validates them and emits one JSON file; a static page reads
that file and does the matching in the browser. Deployed on GitHub Pages it is a
URL you can add to a phone home screen and open at the fridge.

---

## Why it ranks the way it does

Naive "which recipes mention my ingredients" gives useless results, because it
treats saffron and salt as equally important. Every ingredient here sits in one
of three tiers:

| Tier | Meaning | Effect on ranking |
|---|---|---|
| **core** | Remove it and the dish stops existing | Decides cookable or not |
| **supporting** | Changes the dish, but you can work around it | Breaks ties only |
| **pantry** | Assumed present unless switched off | No effect unless missing |

A dish where you have all six core ingredients outranks one where you have nine
of eleven but are missing the rice. That is the whole idea.

Substitutions are resolved through groups in `data/kitchen.yaml`. Pecorino
satisfies a parmesan requirement, and the card says so rather than silently
pretending you had parmesan.

---

## Layout

```
data/
  kitchen.yaml        pantry staples + substitution groups
  recipes/*.yaml      one file per dish
build.py              validates, emits docs/recipes.json
tests/test_build.py   pytest
docs/                 the site — this is what GitHub Pages serves
  index.html
  style.css
  app.js
  recipes.json        generated, committed
```

`docs/recipes.json` is generated but **committed**, because Pages serves the repo
as-is with no build step.

---

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python build.py
pytest -q
```

Serve the site locally — opening `index.html` from disk fails, because `fetch`
is blocked on `file://`:

```bash
python -m http.server 8000 --bind 127.0.0.1 --directory docs
```

`--bind 127.0.0.1` is not optional cargo. Without it Python may bind IPv6-only
and print `Serving HTTP on ::`, at which point a browser resolving `localhost`
to `127.0.0.1` finds nothing there and reports `ERR_ADDRESS_INVALID` (-108).

Then <http://localhost:8000>.

---

## Adding a dish

Create `data/recipes/your-dish.yaml`:

```yaml
name: Pasta alla Norma
family: Pasta
region: Sicily
minutes: 45
core:
  - aubergine
  - passata
  - ricotta salata
supporting:
  - basil
teaches: >
  Salting and frying aubergine properly. Underdone it is spongy and the
  dish never recovers.
```

Then `python build.py && pytest -q` and commit. The filename becomes the id, so
keep it lowercase and hyphenated.

**`build.py` will refuse to build if:**

- a dish has no core ingredients
- an ingredient is both core and supporting — decide whether the dish survives without it
- a pantry staple is listed as core, which would inflate the dish's difficulty
- an ingredient appears in two substitution groups, which makes substitution
  non-transitive and the ranking incoherent
- two dishes share a name

These are deliberately strict. The tiering is a judgement you are making about
the food, and the validator's job is to stop you making it inconsistently.

---

## Deploying

Push, then Settings → Pages → Source: `main`, folder: `/docs`.

Nothing else. No secrets, no environment variables, no build action.

---

## The twin matchers

`normalise()` and `loose_equal()` exist twice: Python in `build.py`, JavaScript
in `docs/app.js`. If they drift, the build stays green while the site silently
mismatches ingredients.

`tests/test_parity.py` guards this automatically — it extracts both functions
from the shipped `app.js`, runs them under node, and compares against the Python
ones. Change one side without the other and the suite fails with the exact word
that diverged. The test skips if node is not installed.

## Naming ingredients

Only qualifiers are stripped before matching: `fresh`, `large`, `ripe` and
similar. Words that name a **different product** are kept, because `chopped
tomatoes`, `tinned tomatoes` and `plum tomatoes` are three things you buy
separately.

Matching is token-subset, so a shorter name satisfies a longer one. That makes
broad names dangerous in the pantry: an entry of `tomatoes` would mark every
tomato product present forever, and dishes would read as ready when they aren't.
`build.py` refuses to build if a pantry entry is broader than any ingredient it
would satisfy. Name the specific product you keep, and relate the rest with a
substitution group so the swap stays visible on the card.

Pantry entries *narrower* than the recipe wording are fine — `dried oregano`
covering a recipe's `oregano` is just precision.

---

## Not implemented, on purpose

- **Quantities.** One egg reads the same as six.
- **Sync between devices.** The cupboard lives in each browser's own storage,
  so the phone and the desktop keep separate lists. The phone is the real one.
- **Directional matching.** "Tenderstem broccoli" in the cupboard satisfies a
  recipe calling for "broccoli", but not the other way round.
- **Method text.** The `teaches` field is a note about technique, not a
  procedure. Cook from a book; use this to decide *which* book page.
