/* La Dispensa — client-side matching engine.
 *
 * No network calls beyond loading recipes.json. No backend. Cupboard state
 * lives in this browser only.
 *
 * WARNING: normalise() below is a twin of the Python one in build.py.
 * If you change the rules here, change them there, and update the tests.
 */

(() => {
  "use strict";

  const KEY_CUPBOARD = "dispensa.cupboard";
  const KEY_PANTRY_OFF = "dispensa.pantryOff";

  /* Only qualifiers belong here — words that never change what you'd buy.
   * Words naming a DIFFERENT PRODUCT ("chopped", "tinned", "dried", "whole")
   * must not be stripped, or one of them becomes a wildcard satisfying all the
   * others. Mirror of NOISE in build.py. */
  const NOISE = new Set(["fresh", "large", "small", "medium", "good",
    "quality", "ripe", "free-range"]);

  function normalise(raw) {
    let s = String(raw || "").toLowerCase().trim().replace(/[.,()]/g, " ");
    return s.split(/\s+/)
      .filter(w => w && !NOISE.has(w))
      .map(w => {
        if (w.endsWith("ies") && w.length > 4) return w.slice(0, -3) + "y";
        if (w.endsWith("oes") && w.length > 4) return w.slice(0, -2);
        if (w.endsWith("s") && !w.endsWith("ss") && w.length > 3) return w.slice(0, -1);
        return w;
      })
      .join(" ");
  }

  /* Token-subset match, so "parmesan" satisfies "parmesan cheese". */
  function looseEqual(a, b) {
    if (a === b) return true;
    const at = a.split(" "), bt = b.split(" ");
    const longer = at.length >= bt.length ? at : bt;
    const shorter = at.length >= bt.length ? bt : at;
    return shorter.length > 0 && shorter.every(t => longer.includes(t));
  }

  /* ---------------- state ---------------- */

  const state = {
    cupboard: load(KEY_CUPBOARD, []),
    pantryOff: load(KEY_PANTRY_OFF, []),
    pantry: [],
    subGroups: [],
    subIndex: {},
    recipes: [],
    showAll: false,
  };

  function load(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch { return fallback; }
  }

  function save(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); }
    catch { /* private browsing — the session still works, it just won't persist */ }
  }

  /* ---------------- engine ---------------- */

  function testIngredient(ingredient, have) {
    const target = normalise(ingredient);
    for (const h of have) {
      if (looseEqual(normalise(h), target)) return { state: "have" };
    }
    const group = state.subIndex[target];
    if (group !== undefined) {
      for (const h of have) {
        if (state.subIndex[normalise(h)] === group) return { state: "sub", via: h };
      }
    }
    return { state: "missing" };
  }

  function scoreRecipe(recipe) {
    const activePantry = state.pantry.filter(p => !state.pantryOff.includes(p));
    const have = state.cupboard.concat(activePantry);

    const evalTier = list => (list || []).map(ing => ({ ing, ...testIngredient(ing, have) }));
    const core = evalTier(recipe.core);
    const supporting = evalTier(recipe.supporting);
    const pantry = evalTier(state.pantry.filter(p =>
      [...(recipe.core || []), ...(recipe.supporting || [])].every(i => normalise(i) !== normalise(p))
    ).slice(0, 6));

    const weight = r => r.state === "have" ? 1 : r.state === "sub" ? 0.85 : 0;
    const ratio = rows => rows.length ? rows.reduce((a, r) => a + weight(r), 0) / rows.length : 1;

    const coreMissing = core.filter(r => r.state === "missing");
    const swaps = core.concat(supporting).filter(r => r.state === "sub");

    let status, tier;
    if (coreMissing.length === 0 && swaps.length === 0) { status = "Cook it tonight"; tier = "ready"; }
    else if (coreMissing.length === 0) { status = "Cook it — with swaps"; tier = "ready"; }
    else if (coreMissing.length === 1) { status = "One ingredient away"; tier = "near"; }
    else { status = coreMissing.length + " short"; tier = "far"; }

    const score = ratio(core) * 100 + ratio(supporting) * 14 - coreMissing.length * 0.01;
    return { recipe, core, supporting, pantry, coreMissing, swaps, status, tier, score };
  }

  /* ---------------- rendering ---------------- */

  const $ = id => document.getElementById(id);

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderCupboard() {
    const chips = $("chips");
    chips.replaceChildren();
    state.cupboard.forEach(item => {
      const chip = el("span", "chip", item);
      const x = el("button", null, "×");
      x.setAttribute("aria-label", "Remove " + item);
      x.addEventListener("click", () => {
        state.cupboard = state.cupboard.filter(c => c !== item);
        save(KEY_CUPBOARD, state.cupboard);
        renderAll();
      });
      chip.append(x);
      chips.append(chip);
    });

    $("cupboard-count").textContent = state.cupboard.length + " saved";
    $("cupboard-empty").hidden = state.cupboard.length > 0;
    $("clear").hidden = state.cupboard.length === 0;
  }

  function renderSuggestions() {
    const box = $("sugg");
    box.replaceChildren();
    const seen = new Set(state.cupboard.map(normalise));
    const pantrySet = new Set(state.pantry.map(normalise));
    const pool = [];
    state.recipes.forEach(r => {
      [...(r.core || []), ...(r.supporting || [])].forEach(i => {
        const key = normalise(i);
        if (!seen.has(key) && !pantrySet.has(key) && !pool.includes(i)) pool.push(i);
      });
    });
    pool.slice(0, 12).forEach(item => {
      const b = el("button", null, "+ " + item);
      b.addEventListener("click", () => addItem(item));
      box.append(b);
    });
  }

  function renderPantry() {
    const box = $("pantry");
    box.replaceChildren();
    state.pantry.forEach(item => {
      const on = !state.pantryOff.includes(item);
      const b = el("button", null, item);
      b.setAttribute("aria-pressed", String(on));
      b.addEventListener("click", () => {
        state.pantryOff = on
          ? state.pantryOff.concat(item)
          : state.pantryOff.filter(p => p !== item);
        save(KEY_PANTRY_OFF, state.pantryOff);
        renderAll();
      });
      box.append(b);
    });
  }

  function rung(label, rows, size) {
    const wrap = el("div", "rung");
    wrap.append(el("span", "rung-label", label));
    const cells = el("div", "cells");
    if (rows.length === 0) cells.append(el("span", "rung-label", "none"));
    rows.forEach(r => {
      const cell = el("span", `cell ${size} ${r.state}`);
      cell.title = r.ing + (r.state === "sub" ? ` (using ${r.via})`
        : r.state === "missing" ? " — missing" : "");
      cells.append(cell);
    });
    wrap.append(cells);
    return wrap;
  }

  function renderResults() {
    const box = $("results");
    box.replaceChildren();

    if (state.cupboard.length === 0) {
      $("results-empty").hidden = false;
      $("toggle-all").hidden = true;
      $("rank-count").textContent = "waiting";
      return;
    }
    $("results-empty").hidden = true;
    $("toggle-all").hidden = false;

    const ranked = state.recipes.map(scoreRecipe).sort((a, b) => b.score - a.score);
    const visible = state.showAll ? ranked : ranked.filter(r => r.tier !== "far").slice(0, 8);
    $("rank-count").textContent = ranked.length + " ranked";

    if (visible.length === 0) {
      box.append(el("p", "empty", "Nothing close yet — add a few more ingredients, or show everything."));
      return;
    }

    visible.forEach(m => {
      const card = el("article", "card " + m.tier);

      const top = el("div", "card-top");
      const left = el("div");
      left.append(el("h2", "card-name", m.recipe.name));
      left.append(el("p", "card-meta",
        [m.recipe.family, m.recipe.region, m.recipe.minutes ? m.recipe.minutes + " min" : null]
          .filter(Boolean).join(" · ")));
      top.append(left, el("span", "status " + m.tier, m.status));
      card.append(top);

      const ladder = el("div", "ladder");
      ladder.append(rung("Core", m.core, "core"));
      ladder.append(rung("Supporting", m.supporting, "supp"));
      ladder.append(rung("Pantry", m.pantry, "pantry"));
      card.append(ladder);

      const notes = el("div", "notes");
      const note = (tagClass, tag, body) => {
        const p = el("p", "note");
        p.append(el("span", "note-tag " + tagClass, tag), el("span", null, body));
        return p;
      };
      if (m.coreMissing.length) {
        notes.append(note("tag-shop", "Buy", m.coreMissing.map(r => r.ing).join(", ")));
      }
      m.swaps.forEach(s => notes.append(note("tag-swap", "Swap", `${s.via} in place of ${s.ing}`)));
      if (m.recipe.teaches) notes.append(note("tag-learn", "Teaches", m.recipe.teaches));
      if (notes.children.length) card.append(notes);

      box.append(card);
    });
  }

  function renderAll() {
    renderCupboard();
    renderSuggestions();
    renderPantry();
    renderResults();
  }

  /* ---------------- actions ---------------- */

  function addItem(raw) {
    const value = String(raw).trim();
    if (!value) return;
    if (!state.cupboard.some(c => normalise(c) === normalise(value))) {
      state.cupboard = state.cupboard.concat(value);
      save(KEY_CUPBOARD, state.cupboard);
    }
    $("entry").value = "";
    renderAll();
  }

  /* ---------------- boot ---------------- */

  async function boot() {
    try {
      const res = await fetch("recipes.json");
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();

      state.pantry = data.pantry || [];
      state.subGroups = data.substitutions || [];
      state.subGroups.forEach((group, n) => {
        group.forEach(item => { state.subIndex[normalise(item)] = n; });
      });
      state.recipes = data.recipes || [];
      $("recipe-count").textContent = state.recipes.length + " dishes";
    } catch (err) {
      $("results-empty").hidden = false;
      $("results-empty").textContent =
        "Couldn't load recipes.json. Run python build.py, then serve this folder over http — " +
        "opening index.html directly from disk blocks the fetch.";
      return;
    }

    $("add").addEventListener("click", () => addItem($("entry").value));
    $("entry").addEventListener("keydown", e => { if (e.key === "Enter") addItem($("entry").value); });
    $("clear").addEventListener("click", () => {
      state.cupboard = [];
      save(KEY_CUPBOARD, []);
      renderAll();
    });
    $("toggle-all").addEventListener("click", () => {
      state.showAll = !state.showAll;
      $("toggle-all").textContent = state.showAll
        ? "Show only what's close"
        : "Show everything, including a shop";
      renderResults();
    });

    renderAll();
  }

  boot();
})();
