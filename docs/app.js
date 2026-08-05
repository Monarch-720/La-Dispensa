/* La Dispensa — client-side matching engine */
'use strict';

// ---------------------------------------------------------------------------
// Firebase config — paste your config object from the Firebase console here
// ---------------------------------------------------------------------------
// After pasting, commit and push. The database key is the household code —
// only people who know the code can read or write it.
// Keep test-mode rules or set rules to: { "rules": { ".read": true, ".write": true } }
const FIREBASE_CONFIG = null; // <-- replace null with your config object

// ---------------------------------------------------------------------------
// Normalisation — must stay in sync with build.py normalise() / _singularise()
// ---------------------------------------------------------------------------

const QUALIFIERS = new Set([
  'fresh', 'large', 'small', 'medium', 'good', 'quality', 'ripe', 'freerange'
]);
const QUALIFIERS_HYPHENATED = ['free-range'];

function normalise(text) {
  let s = text.toLowerCase();
  for (const hq of QUALIFIERS_HYPHENATED) {
    s = s.replace(new RegExp('\\b' + hq.replace('-', '\\-') + '\\b', 'g'), ' ');
  }
  s = s.replace(/['''\-]/g, ' ');
  s = s.replace(/[^a-z0-9 ]/g, '');
  const tokens = s.split(/\s+/).filter(t => t.length > 0);
  const filtered = tokens.filter(t => !QUALIFIERS.has(t));
  const singularised = filtered.map(singularise);
  return new Set(singularised);
}

function singularise(word) {
  if (word.endsWith('ies') && word.length > 4) return word.slice(0, -3) + 'y';
  if (word.endsWith('oes') && word.length > 4) return word.slice(0, -2);
  if (word.endsWith('es') && word.length > 4 && 'sxz'.includes(word[word.length - 3]))
    return word.slice(0, -2);
  if (word.endsWith('s') && !word.endsWith('ss') && word.length > 3)
    return word.slice(0, -1);
  return word;
}

function looseEqual(a, b) {
  const ta = normalise(a);
  const tb = normalise(b);
  const aInB = [...ta].every(t => tb.has(t));
  const bInA = [...tb].every(t => ta.has(t));
  return aInB || bInA;
}

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

const LS_CUPBOARD  = 'dispensa_cupboard';
const LS_PANTRY    = 'dispensa_pantry_off';
const LS_FILTERS   = 'dispensa_filters';
const LS_HOUSEHOLD = 'dispensa_household';
const LS_SHOPPING  = 'dispensa_shopping';

let DATA          = null;
let cupboard      = [];
let pantryOff     = new Set();
let maxComplexity = 3;
let maxTotalMins  = 0;
let sortBy        = 'match';  // 'match' | 'complexity' | 'time'

// Shopping list — [{ id, name, amount, recipe, checked }]
let shoppingList  = [];

// Household sync
let householdCode = null;
let fbRef         = null;
let syncActive    = false;

let searchQuery = '';

const TIME_BUCKETS = [
  { label: 'No limit', value: 0 },
  { label: '< 30m',    value: 30 },
  { label: '< 45m',    value: 45 },
  { label: '< 1h',     value: 60 },
  { label: '< 90m',    value: 90 },
];

const SORT_OPTIONS = [
  { label: 'Best match',  value: 'match' },
  { label: 'Complexity',  value: 'complexity' },
  { label: 'Time',        value: 'time' },
];

function loadState() {
  try {
    const c = localStorage.getItem(LS_CUPBOARD);
    if (c) cupboard = JSON.parse(c);
    const p = localStorage.getItem(LS_PANTRY);
    if (p) pantryOff = new Set(JSON.parse(p));
    const f = localStorage.getItem(LS_FILTERS);
    if (f) {
      const fv = JSON.parse(f);
      maxComplexity = fv.maxComplexity ?? 3;
      maxTotalMins  = fv.maxTotalMins  ?? 0;
      sortBy        = fv.sortBy        ?? 'match';
    }
    householdCode = localStorage.getItem(LS_HOUSEHOLD) || null;
    const s = localStorage.getItem(LS_SHOPPING);
    if (s) shoppingList = JSON.parse(s);
  } catch (_) { /* fresh start */ }
}

function saveState() {
  localStorage.setItem(LS_CUPBOARD, JSON.stringify(cupboard));
  localStorage.setItem(LS_PANTRY, JSON.stringify([...pantryOff]));
  localStorage.setItem(LS_FILTERS, JSON.stringify({ maxComplexity, maxTotalMins, sortBy }));
  localStorage.setItem(LS_SHOPPING, JSON.stringify(shoppingList));
  if (syncActive && fbRef) fbRef.set(cupboard);
}

// ---------------------------------------------------------------------------
// Household sync
// ---------------------------------------------------------------------------

function connectHousehold(code) {
  if (!FIREBASE_CONFIG) {
    alert('Firebase config not set — paste your config into app.js first, then redeploy.');
    return;
  }
  // Sanitise: lowercase, letters/digits/hyphens only
  code = code.trim().toLowerCase().replace(/[^a-z0-9-]/g, '');
  if (!code) return;

  if (!firebase.apps.length) firebase.initializeApp(FIREBASE_CONFIG);

  if (fbRef) fbRef.off('value');

  fbRef = firebase.database().ref('households/' + code + '/cupboard');
  fbRef.on('value', (snap) => {
    const remote = Array.isArray(snap.val()) ? snap.val() : [];
    // Skip if data matches what we already have — avoids feedback loop on our own writes
    if (JSON.stringify([...cupboard].sort()) === JSON.stringify([...remote].sort())) return;
    cupboard = remote;
    localStorage.setItem(LS_CUPBOARD, JSON.stringify(cupboard));
    renderChips();
    render();
  });

  syncActive = true;
  householdCode = code;
  localStorage.setItem(LS_HOUSEHOLD, code);
  updateSyncUI();
}

function disconnectHousehold() {
  if (fbRef) { fbRef.off('value'); fbRef = null; }
  syncActive = false;
  householdCode = null;
  localStorage.removeItem(LS_HOUSEHOLD);
  updateSyncUI();
}

function updateSyncUI() {
  const disconnected = document.getElementById('sync-disconnected');
  const connected    = document.getElementById('sync-connected');
  const codeLabel    = document.getElementById('sync-code-label');
  if (!disconnected || !connected) return;
  if (syncActive && householdCode) {
    disconnected.style.display = 'none';
    connected.style.display    = 'flex';
    if (codeLabel) codeLabel.textContent = householdCode;
  } else {
    disconnected.style.display = 'flex';
    connected.style.display    = 'none';
  }
}

// ---------------------------------------------------------------------------
// Matching
// ---------------------------------------------------------------------------

function findSubGroup(ingredient, substitutions) {
  for (const g of substitutions) {
    for (const m of g.members) {
      if (looseEqual(ingredient, m)) return g;
    }
  }
  return null;
}

function matchIngredient(recipeIng, cupboardItems, activePantry, substitutions) {
  for (const c of cupboardItems) {
    if (looseEqual(recipeIng, c)) return { exact: true, swap: null };
  }
  for (const p of activePantry) {
    if (looseEqual(recipeIng, p)) return { exact: true, swap: null };
  }
  const group = findSubGroup(recipeIng, substitutions);
  if (group) {
    for (const m of group.members) {
      if (looseEqual(recipeIng, m)) continue;
      for (const c of cupboardItems) {
        if (looseEqual(c, m)) return { exact: false, swap: `${c} in place of ${recipeIng}` };
      }
      for (const p of activePantry) {
        if (looseEqual(p, m)) return { exact: false, swap: `${p} in place of ${recipeIng}` };
      }
    }
  }
  return null;
}

function scoreRecipe(recipe, cupboard, pantryOff, substitutions) {
  const activePantry = DATA.pantry.filter(p => !pantryOff.has(p));
  const ings = recipe.ingredients;
  const core       = ings.core       || [];
  const supporting = ings.supporting || [];

  let coreHave = 0, coreSwap = 0, coreMissing = [];
  let suppHave = 0, suppSwap = 0, suppMissing = [];
  const swapNotes = [];
  const coreResults = [];

  for (const ing of core) {
    const m = matchIngredient(ing.name, cupboard, activePantry, substitutions);
    if (m) {
      if (m.exact) { coreHave++; coreResults.push({ ing: ing.name, amount: ing.amount, state: 'have' }); }
      else { coreSwap++; coreResults.push({ ing: ing.name, amount: ing.amount, state: 'swap', note: m.swap }); swapNotes.push(m.swap); }
    } else {
      coreMissing.push({ name: ing.name, amount: ing.amount });
      coreResults.push({ ing: ing.name, amount: ing.amount, state: 'missing' });
    }
  }

  const suppResults = [];
  for (const ing of supporting) {
    const m = matchIngredient(ing.name, cupboard, activePantry, substitutions);
    if (m) {
      if (m.exact) { suppHave++; suppResults.push({ ing: ing.name, amount: ing.amount, state: 'have' }); }
      else { suppSwap++; suppResults.push({ ing: ing.name, amount: ing.amount, state: 'swap', note: m.swap }); swapNotes.push(m.swap); }
    } else {
      suppMissing.push({ name: ing.name, amount: ing.amount });
      suppResults.push({ ing: ing.name, amount: ing.amount, state: 'missing' });
    }
  }

  const pantryResults = (ings.pantry || []).map(ing => {
    const isOff = pantryOff.has(ing.name);
    if (isOff) return { ing: ing.name, amount: ing.amount, state: 'pantry-off' };
    return { ing: ing.name, amount: ing.amount, state: 'have' };
  });

  const coreTotal = core.length;
  const corePresent = coreHave + coreSwap;

  let status;
  if (corePresent === coreTotal && coreSwap === 0) {
    status = 'tonight';
  } else if (corePresent === coreTotal && coreSwap > 0) {
    status = 'swaps';
  } else if (coreMissing.length === 1) {
    status = 'one-away';
  } else {
    status = 'short';
  }

  const coreRatio = coreTotal > 0 ? corePresent / coreTotal : 0;
  const suppTotal = supporting.length;
  const suppRatio = suppTotal > 0 ? (suppHave + suppSwap) / suppTotal : 1;
  const exactBonus = coreTotal > 0 ? coreHave / coreTotal * 0.05 : 0;
  const score = coreRatio * 10 + suppRatio * 0.5 + exactBonus;

  return {
    recipe, status, score, coreResults, suppResults, pantryResults,
    coreMissing, suppMissing, swapNotes,
  };
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

const STATUS_LABELS = {
  'tonight':  'Cook it tonight',
  'swaps':    'Cook it — with swaps',
  'one-away': 'One ingredient away',
  'short':    null,
};

const STATUS_CLASSES = {
  'tonight':  'status-tonight',
  'swaps':    'status-swaps',
  'one-away': 'status-one-away',
  'short':    'status-short',
};

function statusLabel(s, nMissing) {
  if (s === 'short') return `${nMissing} short`;
  return STATUS_LABELS[s];
}

function renderSquare(result, tier) {
  const sq = document.createElement('span');
  sq.className = `sq sq-${tier}`;
  const state = result.state;
  if (state === 'have')           sq.classList.add('sq-have');
  else if (state === 'swap')      sq.classList.add('sq-swap');
  else if (state === 'pantry-off') sq.classList.add('sq-pantry-off');
  else                            sq.classList.add('sq-missing');
  let tip = result.ing;
  if (state === 'swap') tip += ` (swap: ${result.note})`;
  else if (state === 'missing') tip += ' (missing)';
  else if (state === 'pantry-off') tip += ' (pantry off)';
  sq.title = tip;
  return sq;
}

function renderCard(scored) {
  const { recipe, status, coreResults, suppResults, pantryResults, coreMissing, swapNotes } = scored;

  const card = document.createElement('article');
  card.className = 'recipe-card';
  card.addEventListener('click', () => openModal(scored));

  // Header
  const header = document.createElement('div');
  header.className = 'card-header';

  const title = document.createElement('div');
  title.className = 'card-title';
  title.textContent = recipe.name;

  const badge = document.createElement('span');
  badge.className = `status-badge ${STATUS_CLASSES[status]}`;
  badge.textContent = statusLabel(status, coreMissing.length);

  header.append(title, badge);
  card.appendChild(header);

  // Meta line
  if (recipe.prep_minutes != null) {
    const meta = document.createElement('div');
    meta.className = 'card-meta';

    if (recipe.servings != null) {
      const servingsSpan = document.createElement('span');
      servingsSpan.textContent = `Serves ${recipe.servings}`;
      meta.appendChild(servingsSpan);

      const servSep = document.createElement('span');
      servSep.textContent = ' · ';
      meta.appendChild(servSep);
    }

    const timeSpan = document.createElement('span');
    timeSpan.textContent = `${recipe.prep_minutes}m prep · ${recipe.cook_minutes}m cook`;
    meta.appendChild(timeSpan);

    const sep = document.createElement('span');
    sep.textContent = ' · ';
    meta.appendChild(sep);

    const pips = document.createElement('span');
    pips.className = 'complexity-pips';
    pips.setAttribute('title', `Complexity ${recipe.complexity} of 3`);
    for (let i = 1; i <= 3; i++) {
      const pip = document.createElement('span');
      pip.className = 'pip' + (i <= recipe.complexity ? ' pip-earned' : '');
      pips.appendChild(pip);
    }
    meta.appendChild(pips);

    card.appendChild(meta);
  }

  // Tier ladder
  const ladder = document.createElement('div');
  ladder.className = 'tier-ladder';

  const rows = [
    { label: 'Core',       results: coreResults,   tier: 'core' },
    { label: 'Supporting', results: suppResults,    tier: 'supporting' },
    { label: 'Pantry',     results: pantryResults,  tier: 'pantry' },
  ];

  for (const { label, results, tier } of rows) {
    if (results.length === 0) continue;
    const row = document.createElement('div');
    row.className = 'tier-row';
    const lbl = document.createElement('span');
    lbl.className = 'tier-label';
    lbl.textContent = label;
    const squares = document.createElement('div');
    squares.className = 'tier-squares';
    for (const r of results) squares.appendChild(renderSquare(r, tier));
    row.append(lbl, squares);
    ladder.appendChild(row);
  }
  card.appendChild(ladder);

  // Footer hint
  const hint = document.createElement('div');
  hint.className = 'card-hint';
  hint.textContent = 'Tap for recipe';
  card.appendChild(hint);

  // Footer lines
  const lines = document.createElement('div');
  lines.className = 'card-lines';

  if (coreMissing.length > 0) {
    const buyLine = document.createElement('div');
    buyLine.className = 'card-line';
    const buyText = coreMissing.map(m => m.amount ? `${m.name} (${m.amount})` : m.name).join(', ');
    buyLine.innerHTML = `<span class="line-label">Buy</span><span class="buy-items">${buyText}</span>`;
    lines.appendChild(buyLine);
  }

  if (swapNotes.length > 0) {
    const swapLine = document.createElement('div');
    swapLine.className = 'card-line';
    swapLine.innerHTML = `<span class="line-label">Using</span><span class="swap-items">${swapNotes.join(' · ')}</span>`;
    lines.appendChild(swapLine);
  }

  if (lines.children.length > 0) card.appendChild(lines);

  return card;
}

function render() {
  const grid = document.getElementById('recipe-grid');
  const count = document.getElementById('recipe-count');
  grid.innerHTML = '';

  if (!DATA) return;

  const allScored = DATA.recipes.map(r =>
    scoreRecipe(r, cupboard, pantryOff, DATA.substitutions)
  );

  // Search filter — matches recipe name or any core/supporting ingredient
  const sq = searchQuery.trim().toLowerCase();
  const afterSearch = sq ? allScored.filter(s => {
    if (s.recipe.name.toLowerCase().includes(sq)) return true;
    const ings = s.recipe.ingredients;
    return [...(ings.core || []), ...(ings.supporting || [])].some(i => i.toLowerCase().includes(sq));
  }) : allScored;

  const scored = afterSearch.filter(s => {
    const r = s.recipe;
    if ((r.complexity ?? 1) > maxComplexity) return false;
    if (maxTotalMins > 0) {
      const total = (r.prep_minutes || 0) + (r.cook_minutes || 0);
      if (total > maxTotalMins) return false;
    }
    return true;
  });

  const ORDER = { tonight: 0, swaps: 1, 'one-away': 2, short: 3 };
  scored.sort((a, b) => {
    // Status tier is always primary
    const od = ORDER[a.status] - ORDER[b.status];
    if (od !== 0) return od;
    // Secondary sort
    if (sortBy === 'complexity') {
      const cd = a.recipe.complexity - b.recipe.complexity;
      if (cd !== 0) return cd;
    } else if (sortBy === 'time') {
      const ta = (a.recipe.prep_minutes || 0) + (a.recipe.cook_minutes || 0);
      const tb = (b.recipe.prep_minutes || 0) + (b.recipe.cook_minutes || 0);
      const td = ta - tb;
      if (td !== 0) return td;
    }
    return b.score - a.score;
  });

  const total = allScored.length;
  const shown = scored.length;
  if (sq) {
    count.textContent = `${shown} result${shown !== 1 ? 's' : ''} for "${sq}"`;
  } else if (shown < total) {
    count.textContent = `${shown} of ${total} recipe${total !== 1 ? 's' : ''} (filtered)`;
  } else {
    count.textContent = `${shown} recipe${shown !== 1 ? 's' : ''}`;
  }

  if (scored.length === 0) {
    grid.innerHTML = '<div class="empty-state"><strong>No recipes match</strong>Try removing a filter or adding more ingredients.</div>';
    return;
  }

  for (const s of scored) grid.appendChild(renderCard(s));
}

// ---------------------------------------------------------------------------
// Cupboard chips
// ---------------------------------------------------------------------------

function addIngredient(raw) {
  const val = raw.trim();
  if (!val) return;
  if (cupboard.some(c => looseEqual(c, val))) return;
  cupboard.push(val);
  saveState();
  renderChips();
  render();
}

function removeIngredient(val) {
  cupboard = cupboard.filter(c => c !== val);
  saveState();
  renderChips();
  render();
}

function renderChips() {
  const container = document.getElementById('chips');
  container.innerHTML = '';
  for (const item of cupboard) {
    const chip = document.createElement('span');
    chip.className = 'chip';
    const lbl = document.createElement('span');
    lbl.textContent = item;
    const btn = document.createElement('button');
    btn.className = 'chip-remove';
    btn.textContent = '×';
    btn.setAttribute('aria-label', `Remove ${item}`);
    btn.addEventListener('click', () => removeIngredient(item));
    chip.append(lbl, btn);
    container.appendChild(chip);
  }
}

// ---------------------------------------------------------------------------
// Autocomplete
// ---------------------------------------------------------------------------

function buildSuggestions() {
  if (!DATA) return [];
  const seen = new Set();
  const out = [];
  for (const r of DATA.recipes) {
    const ings = r.ingredients;
    for (const tier of ['core', 'supporting']) {
      for (const ing of (ings[tier] || [])) {
        const key = normalise(ing.name);
        const keyStr = [...key].sort().join('|');
        if (!seen.has(keyStr)) { seen.add(keyStr); out.push(ing.name); }
      }
    }
  }
  return out.sort((a, b) => a.localeCompare(b));
}

function initAutocomplete(suggestions) {
  const input  = document.getElementById('ingredient-input');
  const list   = document.getElementById('autocomplete-list');
  let activeIdx = -1;
  let visible  = [];

  function showList(items) {
    list.innerHTML = '';
    visible = items;
    activeIdx = -1;
    if (items.length === 0) { list.classList.remove('open'); return; }
    for (let i = 0; i < items.length; i++) {
      const li = document.createElement('li');
      li.textContent = items[i];
      li.addEventListener('mousedown', (e) => {
        e.preventDefault();
        input.value = items[i];
        list.classList.remove('open');
        addIngredient(items[i]);
        input.value = '';
      });
      list.appendChild(li);
    }
    list.classList.add('open');
  }

  function highlight(idx) {
    const items = list.querySelectorAll('li');
    items.forEach((li, i) => li.classList.toggle('active', i === idx));
    activeIdx = idx;
  }

  input.addEventListener('input', () => {
    const q = input.value.trim().toLowerCase();
    if (q.length < 1) { list.classList.remove('open'); return; }
    const matches = suggestions.filter(s => s.toLowerCase().includes(q)).slice(0, 8);
    showList(matches);
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); highlight(Math.min(activeIdx + 1, visible.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(Math.max(activeIdx - 1, 0)); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      const val = activeIdx >= 0 ? visible[activeIdx] : input.value;
      addIngredient(val);
      input.value = '';
      list.classList.remove('open');
    }
    else if (e.key === 'Escape') { list.classList.remove('open'); }
  });

  document.addEventListener('click', (e) => {
    if (!input.contains(e.target) && !list.contains(e.target))
      list.classList.remove('open');
  });
}

// ---------------------------------------------------------------------------
// Pantry toggles
// ---------------------------------------------------------------------------

function renderPantryToggles() {
  const container = document.getElementById('pantry-toggles');
  container.innerHTML = '';
  if (!DATA) return;
  for (const item of DATA.pantry) {
    const label = document.createElement('label');
    label.className = 'pantry-toggle' + (pantryOff.has(item) ? ' off' : '');

    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = !pantryOff.has(item);
    cb.addEventListener('change', () => {
      if (cb.checked) pantryOff.delete(item);
      else pantryOff.add(item);
      label.className = 'pantry-toggle' + (pantryOff.has(item) ? ' off' : '');
      saveState();
      render();
    });

    const span = document.createElement('span');
    span.textContent = item;
    label.append(cb, span);
    container.appendChild(label);
  }
}

// ---------------------------------------------------------------------------
// Filters
// ---------------------------------------------------------------------------

function renderFilters() {
  const compContainer = document.getElementById('filter-complexity');
  const timeContainer = document.getElementById('filter-time');
  const sortContainer = document.getElementById('filter-sort');
  if (!compContainer || !timeContainer || !sortContainer) return;

  // Complexity buttons
  compContainer.innerHTML = '';
  for (const v of [1, 2, 3]) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'filter-btn' + (v === maxComplexity ? ' active' : '');
    btn.textContent = v;
    btn.addEventListener('click', () => {
      maxComplexity = v;
      saveState();
      renderFilters();
      render();
    });
    compContainer.appendChild(btn);
  }

  // Time select
  timeContainer.innerHTML = '';
  for (const { label, value } of TIME_BUCKETS) {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = label;
    opt.selected = value === maxTotalMins;
    timeContainer.appendChild(opt);
  }
  timeContainer.onchange = () => {
    maxTotalMins = Number(timeContainer.value);
    saveState();
    render();
  };

  // Sort buttons
  sortContainer.innerHTML = '';
  for (const { label, value } of SORT_OPTIONS) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'filter-btn' + (value === sortBy ? ' active' : '');
    btn.textContent = label;
    btn.addEventListener('click', () => {
      sortBy = value;
      saveState();
      renderFilters();
      render();
    });
    sortContainer.appendChild(btn);
  }
}

// ---------------------------------------------------------------------------
// Modal
// ---------------------------------------------------------------------------

function openModal(scored) {
  closeModal();
  const { recipe, status, coreResults, suppResults, coreMissing, suppMissing, swapNotes } = scored;

  const overlay = document.createElement('div');
  overlay.id = 'recipe-modal';
  overlay.className = 'modal-overlay';

  const box = document.createElement('div');
  box.className = 'modal-box';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');

  // ── Header ──
  const hdr = document.createElement('div');
  hdr.className = 'modal-hdr';

  const titleRow = document.createElement('div');
  titleRow.className = 'modal-title-row';

  const titleEl = document.createElement('h2');
  titleEl.className = 'modal-title';
  titleEl.textContent = recipe.name;

  const closeBtn = document.createElement('button');
  closeBtn.className = 'modal-close';
  closeBtn.textContent = '×';
  closeBtn.setAttribute('aria-label', 'Close');
  closeBtn.addEventListener('click', closeModal);

  titleRow.append(titleEl, closeBtn);

  const sub = document.createElement('div');
  sub.className = 'modal-sub';

  const badgeEl = document.createElement('span');
  badgeEl.className = `status-badge ${STATUS_CLASSES[status]}`;
  badgeEl.textContent = statusLabel(status, coreMissing.length);

  let servingsEl = null;
  if (recipe.servings != null) {
    servingsEl = document.createElement('span');
    servingsEl.className = 'modal-servings';
    servingsEl.textContent = `Serves ${recipe.servings}`;
  }

  const timeEl = document.createElement('span');
  timeEl.className = 'modal-time';
  timeEl.textContent = `${recipe.prep_minutes}m prep + ${recipe.cook_minutes}m cook`;

  const pipsEl = document.createElement('span');
  pipsEl.className = 'complexity-pips';
  for (let i = 1; i <= 3; i++) {
    const pip = document.createElement('span');
    pip.className = 'pip' + (i <= recipe.complexity ? ' pip-earned' : '');
    pipsEl.appendChild(pip);
  }

  if (servingsEl) sub.append(badgeEl, servingsEl, timeEl, pipsEl);
  else sub.append(badgeEl, timeEl, pipsEl);
  hdr.append(titleRow, sub);
  box.appendChild(hdr);

  // ── Ingredients ──
  const ingsSection = document.createElement('div');
  ingsSection.className = 'modal-section';

  const ingsSectionTitle = document.createElement('div');
  ingsSectionTitle.className = 'modal-section-title';
  ingsSectionTitle.textContent = 'Ingredients';
  ingsSection.appendChild(ingsSectionTitle);

  const ingsList = document.createElement('ul');
  ingsList.className = 'modal-ings';

  for (const r of coreResults) {
    ingsList.appendChild(makeIngRow(r, false));
  }
  if (suppResults.length > 0) {
    const suppLbl = document.createElement('li');
    suppLbl.className = 'modal-ing-tier-label';
    suppLbl.textContent = 'Also useful';
    ingsList.appendChild(suppLbl);
    for (const r of suppResults) {
      ingsList.appendChild(makeIngRow(r, true));
    }
  }
  ingsSection.appendChild(ingsList);
  box.appendChild(ingsSection);

  // ── Method ──
  if (recipe.method && recipe.method.length > 0) {
    const methodSection = document.createElement('div');
    methodSection.className = 'modal-section';
    const methodTitle = document.createElement('div');
    methodTitle.className = 'modal-section-title';
    methodTitle.textContent = 'Method';
    methodSection.appendChild(methodTitle);
    const ol = document.createElement('ol');
    ol.className = 'modal-method';
    for (const step of recipe.method) {
      const li = document.createElement('li');
      li.textContent = step;
      ol.appendChild(li);
    }
    methodSection.appendChild(ol);
    box.appendChild(methodSection);
  }

  // ── Teaches ──
  if (recipe.teaches) {
    const teachSection = document.createElement('div');
    teachSection.className = 'modal-section modal-teaches';
    const teachTitle = document.createElement('div');
    teachTitle.className = 'modal-section-title';
    teachTitle.textContent = 'What this teaches';
    teachSection.appendChild(teachTitle);
    const teachText = document.createElement('p');
    teachText.className = 'teaches-text';
    teachText.textContent = recipe.teaches.trim();
    teachSection.appendChild(teachText);
    box.appendChild(teachSection);
  }

  // ── Footer: Add to shopping list / Cook it buttons ──
  const hasMissing = coreMissing.length > 0 || suppMissing.length > 0;
  if (hasMissing || status === 'tonight' || status === 'swaps') {
    const footer = document.createElement('div');
    footer.className = 'modal-footer';

    if (hasMissing) {
      const addBtn = document.createElement('button');
      addBtn.className = 'shopping-add-btn';
      addBtn.textContent = 'Add missing to shopping list';
      addBtn.addEventListener('click', () => {
        addMissingToShoppingList(scored);
        addBtn.textContent = 'Added';
        addBtn.disabled = true;
      });
      footer.appendChild(addBtn);
    }

    if (status === 'tonight' || status === 'swaps') {
      const cookBtn = document.createElement('button');
      cookBtn.className = 'cook-btn';
      cookBtn.textContent = 'Cooked this — clear from cupboard';
      cookBtn.addEventListener('click', () => cookIt(recipe, coreResults));
      footer.appendChild(cookBtn);
    }

    box.appendChild(footer);
  }

  overlay.appendChild(box);
  document.body.appendChild(overlay);
  document.body.style.overflow = 'hidden';

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeModal();
  });

  const handleEsc = (e) => { if (e.key === 'Escape') closeModal(); };
  document.addEventListener('keydown', handleEsc);
  overlay._escHandler = handleEsc;
}

function makeIngRow(result, isSupp) {
  const li = document.createElement('li');
  li.className = `modal-ing modal-ing-${result.state}` + (isSupp ? ' modal-ing-supp' : '');
  const dot = document.createElement('span');
  dot.className = 'modal-ing-dot';
  const nameEl = document.createElement('span');
  nameEl.className = 'modal-ing-name';
  nameEl.textContent = result.ing;
  li.append(dot, nameEl);
  if (result.amount) {
    const amountEl = document.createElement('span');
    amountEl.className = 'modal-ing-amount';
    amountEl.textContent = result.amount;
    li.appendChild(amountEl);
  }
  if (result.state === 'swap' && result.note) {
    const note = document.createElement('span');
    note.className = 'modal-ing-note';
    note.textContent = `(${result.note})`;
    li.appendChild(note);
  }
  return li;
}

function closeModal() {
  const modal = document.getElementById('recipe-modal');
  if (modal) {
    if (modal._escHandler) document.removeEventListener('keydown', modal._escHandler);
    modal.remove();
    document.body.style.overflow = '';
  }
}

function cookIt(recipe, coreResults) {
  // Remove matched core ingredients from cupboard
  const matched = coreResults.filter(r => r.state === 'have').map(r => r.ing);
  cupboard = cupboard.filter(c => !matched.some(m => looseEqual(c, m)));
  saveState();
  renderChips();
  render();
  closeModal();
}

// ---------------------------------------------------------------------------
// Shopping list
// ---------------------------------------------------------------------------

function makeShoppingId() {
  if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function addMissingToShoppingList(scored) {
  const { recipe, coreMissing, suppMissing } = scored;
  const items = [...coreMissing, ...suppMissing];
  if (items.length === 0) return;

  for (const item of items) {
    const alreadyListed = shoppingList.some(s =>
      !s.checked && s.recipe === recipe.name && looseEqual(s.name, item.name)
    );
    if (alreadyListed) continue;
    shoppingList.push({
      id: makeShoppingId(),
      name: item.name,
      amount: item.amount,
      recipe: recipe.name,
      checked: false,
    });
  }

  saveState();
  renderShoppingBadge();
  renderShoppingPanelContent();
}

function toggleShoppingItem(id) {
  const item = shoppingList.find(s => s.id === id);
  if (!item) return;
  item.checked = !item.checked;
  if (item.checked) addIngredient(item.name); // flows straight into the cupboard
  saveState();
  renderShoppingBadge();
  renderShoppingPanelContent();
}

function clearCheckedShoppingItems() {
  shoppingList = shoppingList.filter(s => !s.checked);
  saveState();
  renderShoppingBadge();
  renderShoppingPanelContent();
}

function clearAllShoppingItems() {
  if (shoppingList.length === 0) return;
  if (!confirm('Clear the entire shopping list?')) return;
  shoppingList = [];
  saveState();
  renderShoppingBadge();
  renderShoppingPanelContent();
}

function renderShoppingBadge() {
  const badge = document.getElementById('shopping-badge');
  if (!badge) return;
  const count = shoppingList.filter(s => !s.checked).length;
  badge.textContent = String(count);
  badge.hidden = count === 0;
}

function openShoppingPanel() {
  closeModal();
  closeShoppingPanel();

  const overlay = document.createElement('div');
  overlay.id = 'shopping-panel';
  overlay.className = 'modal-overlay';

  const box = document.createElement('div');
  box.className = 'modal-box shopping-box';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');

  const hdr = document.createElement('div');
  hdr.className = 'modal-hdr';

  const titleRow = document.createElement('div');
  titleRow.className = 'modal-title-row';

  const titleEl = document.createElement('h2');
  titleEl.className = 'modal-title';
  titleEl.textContent = 'Shopping list';

  const closeBtn = document.createElement('button');
  closeBtn.className = 'modal-close';
  closeBtn.textContent = '×';
  closeBtn.setAttribute('aria-label', 'Close');
  closeBtn.addEventListener('click', closeShoppingPanel);

  titleRow.append(titleEl, closeBtn);
  hdr.appendChild(titleRow);
  box.appendChild(hdr);

  const content = document.createElement('div');
  content.id = 'shopping-panel-content';
  content.className = 'modal-section';
  box.appendChild(content);

  overlay.appendChild(box);
  document.body.appendChild(overlay);
  document.body.style.overflow = 'hidden';

  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeShoppingPanel();
  });

  const handleEsc = (e) => { if (e.key === 'Escape') closeShoppingPanel(); };
  document.addEventListener('keydown', handleEsc);
  overlay._escHandler = handleEsc;

  renderShoppingPanelContent();
}

function closeShoppingPanel() {
  const panel = document.getElementById('shopping-panel');
  if (panel) {
    if (panel._escHandler) document.removeEventListener('keydown', panel._escHandler);
    panel.remove();
    document.body.style.overflow = '';
  }
}

function renderShoppingPanelContent() {
  const content = document.getElementById('shopping-panel-content');
  if (!content) return;
  content.innerHTML = '';

  if (shoppingList.length === 0) {
    const empty = document.createElement('p');
    empty.className = 'shopping-empty';
    empty.textContent = 'Nothing on your list yet — open a recipe and add its missing ingredients.';
    content.appendChild(empty);
    return;
  }

  const controls = document.createElement('div');
  controls.className = 'shopping-controls';

  const clearCheckedBtn = document.createElement('button');
  clearCheckedBtn.type = 'button';
  clearCheckedBtn.className = 'shopping-clear-btn';
  clearCheckedBtn.textContent = 'Clear checked';
  clearCheckedBtn.addEventListener('click', clearCheckedShoppingItems);

  const clearAllBtn = document.createElement('button');
  clearAllBtn.type = 'button';
  clearAllBtn.className = 'shopping-clear-btn';
  clearAllBtn.textContent = 'Clear all';
  clearAllBtn.addEventListener('click', clearAllShoppingItems);

  controls.append(clearCheckedBtn, clearAllBtn);
  content.appendChild(controls);

  // Group by recipe, preserving first-seen order
  const groups = new Map();
  for (const item of shoppingList) {
    if (!groups.has(item.recipe)) groups.set(item.recipe, []);
    groups.get(item.recipe).push(item);
  }

  const list = document.createElement('div');
  list.className = 'shopping-list';
  for (const [recipeName, items] of groups) {
    const groupLbl = document.createElement('div');
    groupLbl.className = 'shopping-group-label';
    groupLbl.textContent = recipeName;
    list.appendChild(groupLbl);
    for (const item of items) list.appendChild(makeShoppingRow(item));
  }
  content.appendChild(list);
}

function makeShoppingRow(item) {
  const row = document.createElement('label');
  row.className = 'shopping-row' + (item.checked ? ' shopping-row-checked' : '');

  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.checked = item.checked;
  cb.addEventListener('change', () => toggleShoppingItem(item.id));

  const text = document.createElement('span');
  text.className = 'shopping-row-text';
  text.textContent = item.amount ? `${item.name} — ${item.amount}` : item.name;

  row.append(cb, text);
  return row;
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------

function showError(msg) {
  const grid = document.getElementById('recipe-grid');
  grid.innerHTML = `<div class="error-box"><strong>Could not load recipes.json</strong><br>${msg}</div>`;
}

async function init() {
  loadState();

  const addBtn = document.getElementById('add-btn');
  const input  = document.getElementById('ingredient-input');

  addBtn.addEventListener('click', () => {
    addIngredient(input.value);
    input.value = '';
  });

  // Shopping list panel
  const shoppingToggle = document.getElementById('shopping-toggle');
  if (shoppingToggle) shoppingToggle.addEventListener('click', openShoppingPanel);
  renderShoppingBadge();

  // Mobile rail toggle
  const railToggle = document.getElementById('rail-toggle');
  const collapsible = document.getElementById('collapsible-rail');
  if (railToggle && collapsible) {
    railToggle.addEventListener('click', () => {
      const open = document.body.classList.toggle('rail-open');
      railToggle.textContent = open ? 'Close' : 'Filters';
    });
  }

  // Household sync UI
  const householdInput = document.getElementById('household-input');
  const syncBtn        = document.getElementById('sync-btn');
  const unsyncBtn      = document.getElementById('unsync-btn');

  if (syncBtn && householdInput) {
    syncBtn.addEventListener('click', () => {
      connectHousehold(householdInput.value);
      householdInput.value = '';
    });
    householdInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        connectHousehold(householdInput.value);
        householdInput.value = '';
      }
    });
  }
  if (unsyncBtn) unsyncBtn.addEventListener('click', disconnectHousehold);

  // Search
  const searchInput = document.getElementById('search-input');
  if (searchInput) {
    searchInput.addEventListener('input', () => {
      searchQuery = searchInput.value;
      render();
    });
  }

  // Auto-reconnect if previously paired
  if (householdCode && FIREBASE_CONFIG) connectHousehold(householdCode);
  updateSyncUI();

  try {
    const res = await fetch('./recipes.json');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    DATA = await res.json();
  } catch (err) {
    const isFile = location.protocol === 'file:';
    showError(
      isFile
        ? `You opened this page directly from disk. <code>fetch()</code> is blocked on <code>file://</code>. ` +
          `Serve it with: <code>python -m http.server 8000 --bind 127.0.0.1 --directory docs</code> ` +
          `then open <code>http://127.0.0.1:8000</code>.`
        : `${err.message} — make sure <code>recipes.json</code> is present in the <code>docs/</code> directory ` +
          `and run <code>python build.py</code> to regenerate it.`
    );
    return;
  }

  renderChips();
  renderPantryToggles();
  renderFilters();

  const suggestions = buildSuggestions();
  initAutocomplete(suggestions);

  render();
}

document.addEventListener('DOMContentLoaded', init);
