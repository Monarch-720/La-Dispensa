"""Guards the twin implementations of the matcher.

normalise() and loose_equal() exist twice: Python in build.py, JavaScript in
docs/app.js. If they drift, the build stays green while the site silently
mismatches ingredients — the worst possible failure, because nothing tells you.

This test extracts the functions from the shipped app.js and runs them against
the Python ones. It needs node on PATH; if node is missing the test skips
rather than fails, so the suite still runs on a machine without it.
"""

import json
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from build import loose_equal, normalise  # noqa: E402

APP_JS = ROOT / "docs" / "app.js"

WORDS = [
    "Parmesan", "  PLUM TOMATOES  ", "fresh rosemary", "large, ripe onions",
    "anchovies", "potatoes", "free-range eggs", "cannellini beans",
    "watercress", "peas", "chopped tomatoes", "tinned tomatoes",
    "dried porcini", "tomato puree", "vegetable oil", "stale bread",
    "carnaroli rice", "cavolo nero", "veal escalopes", "pecorino",
]

PAIRS = [
    ("chopped tomatoes", "plum tomatoes"),
    ("tomatoes", "plum tomatoes"),
    ("dried oregano", "oregano"),
    ("parmesan", "parmesan cheese"),
    ("tinned tomatoes", "chopped tomatoes"),
    ("sage", "rosemary"),
    ("onion", "spring onion"),
    ("cannellini beans", "beans"),
]

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not installed"
)


def _run_js():
    """Extract the two functions from app.js and evaluate them under node."""
    src = APP_JS.read_text()

    def grab(pattern, label):
        match = re.search(pattern, src, re.S)
        if not match:
            pytest.fail(
                f"could not find {label} in app.js — if it was renamed or "
                f"reformatted, update the pattern here, because this test is "
                f"the only thing keeping the two matchers in step."
            )
        return match.group(0)

    parts = [
        grab(r"const NOISE = new Set\(\[.*?\]\);", "NOISE"),
        grab(r"function normalise\(raw\) \{.*?\n  \}", "normalise()"),
        grab(r"function looseEqual\(a, b\) \{.*?\n  \}", "looseEqual()"),
    ]
    harness = "\n".join(parts) + """
const [words, pairs] = JSON.parse(process.argv[2]);
console.log(JSON.stringify([
  words.map(normalise),
  pairs.map(([a, b]) => looseEqual(normalise(a), normalise(b)))
]));
"""
    # A temp file rather than `node -e`, because -e shifts process.argv and the
    # payload lands in a different slot.
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "parity.js"
        script.write_text(harness)
        result = subprocess.run(
            ["node", str(script), json.dumps([WORDS, PAIRS])],
            capture_output=True, text=True, timeout=30,
        )
    if result.returncode != 0:
        pytest.fail(f"node failed: {result.stderr[:400]}")
    return json.loads(result.stdout)


@pytest.fixture(scope="module")
def js():
    return _run_js()


def test_normalise_matches_javascript(js):
    js_words, _ = js
    mismatches = [
        (w, normalise(w), j) for w, j in zip(WORDS, js_words) if normalise(w) != j
    ]
    assert not mismatches, (
        "normalise() has drifted between build.py and docs/app.js: "
        + "; ".join(f"{w!r} py={p!r} js={j!r}" for w, p, j in mismatches)
    )


def test_loose_equal_matches_javascript(js):
    _, js_pairs = js
    mismatches = [
        (pair, loose_equal(normalise(pair[0]), normalise(pair[1])), j)
        for pair, j in zip(PAIRS, js_pairs)
        if loose_equal(normalise(pair[0]), normalise(pair[1])) is not j
    ]
    assert not mismatches, (
        "looseEqual() has drifted between build.py and docs/app.js: "
        + "; ".join(f"{p} py={a} js={b}" for p, a, b in mismatches)
    )
