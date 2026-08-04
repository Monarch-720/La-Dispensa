"""
test_parity.py — verify Python normalise()/loose_equal() and JS equivalents agree.

Extracts JS implementations from docs/app.js with regex, runs them under node,
and compares output to Python. Skips if node is not on PATH.
"""

import json
import re
import shutil
import subprocess
import sys
import textwrap
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from build import normalise, loose_equal


NODE = shutil.which("node")
APP_JS = Path(__file__).parent.parent / "docs" / "app.js"


# Shared corpus of awkward inputs to cross-check
NORMALISE_INPUTS = [
    "Parmesan",
    "parmesan cheese",
    "tinned tomatoes",
    "chopped tomatoes",
    "plum tomatoes",
    "fresh large ripe tomatoes",
    "dried oregano",
    "oregano",
    "free-range eggs",
    "flat leaf parsley",
    "olive oil",
    "garlic cloves",
    "cavolo nero",
    "arborio rice",
    "passata",
    "chicken stock",
    "Spaghetti",
    "dried cannellini beans",
    "stale crusty bread",
    "pecorino romano",
    # ies→y singulariser exercises
    "anchovies",
    "berries",
    "capers",       # ss guard (no change)
    "tomatoes",     # oes→o
]

LOOSE_EQUAL_PAIRS = [
    ("parmesan", "parmesan cheese", True),
    ("parmesan cheese", "parmesan", True),
    ("parmesan", "pecorino", False),
    ("tinned tomatoes", "chopped tomatoes", False),
    ("tinned tomatoes", "plum tomatoes", False),
    ("dried oregano", "oregano", True),
    ("garlic", "garlic cloves", True),
    ("olive oil", "olive oil", True),
    ("eggs", "egg", True),
    ("flat leaf parsley", "parsley", True),
    ("fresh parsley", "flat leaf parsley", False),
]


def _extract_js_functions(js_text: str) -> str:
    """
    Extract the normalisation block from app.js and wrap in a test harness.

    We extract:
      - QUALIFIERS and QUALIFIERS_HYPHENATED const declarations
      - singularise(), normalise(), looseEqual() function bodies
    """

    def extract_fn_body(text: str, name: str) -> str:
        m = re.search(rf"(function {re.escape(name)}\s*\([^)]*\)\s*\{{)", text)
        if not m:
            pytest.skip(f"Could not find function {name}() in app.js — parity test skipped")
        depth = 0
        i = m.start()
        while i < len(text):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return text[m.start() : i + 1]
            i += 1
        raise ValueError(f"Unbalanced braces in {name}()")

    def extract_const(text: str, name: str) -> str:
        # Match `const NAME = ...;` potentially spanning multiple lines for arrays/sets.
        m = re.search(rf"^const {re.escape(name)}\s*=", text, re.MULTILINE)
        if not m:
            return ""
        # Find the semicolon that ends this declaration (not inside brackets)
        depth = 0
        i = m.start()
        while i < len(text):
            if text[i] in "([{": depth += 1
            elif text[i] in ")]}": depth -= 1
            elif text[i] == ";" and depth == 0:
                return text[m.start() : i + 1]
            i += 1
        return text[m.start():]

    qualifiers      = extract_const(js_text, "QUALIFIERS")
    qualifiers_hyph = extract_const(js_text, "QUALIFIERS_HYPHENATED")
    sing_fn   = extract_fn_body(js_text, "singularise")
    norm_fn   = extract_fn_body(js_text, "normalise")
    loose_fn  = extract_fn_body(js_text, "looseEqual")

    harness = textwrap.dedent(f"""
        {qualifiers}
        {qualifiers_hyph}
        {sing_fn}
        {norm_fn}
        {loose_fn}

        const input = JSON.parse(process.argv[2]);
        const results = {{}};

        if (input.normalise) {{
            results.normalise = {{}};
            for (const s of input.normalise) {{
                const tokens = Array.from(normalise(s)).sort();
                results.normalise[s] = tokens;
            }}
        }}
        if (input.looseEqual) {{
            results.looseEqual = [];
            for (const [a, b] of input.looseEqual) {{
                results.looseEqual.push(looseEqual(a, b));
            }}
        }}
        process.stdout.write(JSON.stringify(results));
    """)
    return harness


def _run_node(harness: str, payload: dict) -> dict:
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".js", delete=False, encoding="utf-8"
    ) as f:
        f.write(harness)
        tmp = f.name
    try:
        result = subprocess.run(
            [NODE, tmp, json.dumps(payload)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            pytest.fail(f"node exited {result.returncode}: {result.stderr}")
        return json.loads(result.stdout)
    finally:
        Path(tmp).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# The tests themselves
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def js_results():
    if not NODE:
        pytest.skip("node not on PATH")
    if not APP_JS.exists():
        pytest.skip("docs/app.js not built yet")
    js_text = APP_JS.read_text(encoding="utf-8")
    harness = _extract_js_functions(js_text)
    payload = {
        "normalise": NORMALISE_INPUTS,
        "looseEqual": [[a, b] for a, b, _ in LOOSE_EQUAL_PAIRS],
    }
    return _run_node(harness, payload)


@pytest.mark.skipif(not NODE, reason="node not on PATH")
@pytest.mark.skipif(not APP_JS.exists(), reason="docs/app.js not built yet")
class TestParity:
    def test_normalise_parity(self, js_results):
        js_norm = js_results.get("normalise", {})
        mismatches = []
        for s in NORMALISE_INPUTS:
            py_result = sorted(normalise(s))
            js_result = sorted(js_norm.get(s, []))
            if py_result != js_result:
                mismatches.append(
                    f"  Input: {s!r}\n"
                    f"    Python: {py_result}\n"
                    f"    JS:     {js_result}"
                )
        if mismatches:
            pytest.fail(
                "normalise() Python/JS parity failure — the two implementations have drifted:\n"
                + "\n".join(mismatches)
            )

    def test_loose_equal_parity(self, js_results):
        js_le = js_results.get("looseEqual", [])
        mismatches = []
        for i, (a, b, _expected) in enumerate(LOOSE_EQUAL_PAIRS):
            py_result = loose_equal(a, b)
            js_result = js_le[i] if i < len(js_le) else None
            if py_result != js_result:
                mismatches.append(
                    f"  ({a!r}, {b!r}): Python={py_result}, JS={js_result}"
                )
        if mismatches:
            pytest.fail(
                "looseEqual() Python/JS parity failure:\n" + "\n".join(mismatches)
            )
