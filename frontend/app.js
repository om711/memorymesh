/* MemoryMesh frontend. Plain JS, no build step.
 * All user/LLM text is inserted with textContent (never innerHTML), so stored
 * statements can't inject markup. */
'use strict';

// ---------- vocabulary: engine names -> plain English ----------
const VERDICT = {
  NEW:           { label: 'Added',            tone: 'current' },
  COEXIST:       { label: 'Kept both',        tone: 'current' },
  DUPLICATE:     { label: 'Confirmed',        tone: 'current' },
  REFINE:        { label: 'Refined',          tone: 'current' },
  SUPERSEDE:     { label: 'Replaced',         tone: 'current' },
  HISTORICAL:    { label: 'Filed as history', tone: 'history' },
  DISPUTED:      { label: 'Disputed',         tone: 'disputed' },
  RETRACT:       { label: 'Retracted',        tone: 'retracted' },
  IGNORED:       { label: 'Ignored',          tone: 'retracted' },
  NEEDS_REVIEW:  { label: 'Needs review',     tone: 'review' },
  REVIEW_ACCEPT: { label: 'Reviewer accepted', tone: 'current' },
  REVIEW_REJECT: { label: 'Reviewer rejected', tone: 'retracted' },
};
const STATUS = {
  active:       { label: 'Current',      tone: 'current' },
  historical:   { label: 'History',      tone: 'history' },
  disputed:     { label: 'Disputed',     tone: 'disputed' },
  needs_review: { label: 'Needs review', tone: 'review' },
  retracted:    { label: 'Retracted',    tone: 'retracted' },
  rejected:     { label: 'Rejected',     tone: 'retracted' },
  expired:      { label: 'Expired',      tone: 'history' },
};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const state = {
  health: null, sources: [], scenario: null,
  nextStep: 1, stepTones: [],
  facts: [], factsById: new Map(), decisions: [], review: [], subjects: [],
  tab: 'decisions', preview: [], previewText: '', previewSource: null, previewObserved: '',
  timelineSubject: '',
};

// ---------- helpers ----------
const $ = (id) => document.getElementById(id);

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'style') {
      for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith('--')) el.style.setProperty(sk, String(sv));
        else el.style[sk] = sv;
      }
    }
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : String(kid));
  }
  return el;
}

/** Replace an element's children; skips null/false and flattens arrays. */
function fill(el, ...kids) {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
  return el;
}

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw new Error(errorText(res.status, data));
  return data;
}

function errorText(status, data) {
  const d = data && data.detail;
  if (Array.isArray(d)) {
    return d.map((e) => `${(e.loc || []).slice(1).join('.') || 'input'}: ${e.msg}`).join('; ');
  }
  if (typeof d === 'string') return d;
  return `Request failed (HTTP ${status}).`;
}

function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
function fmtDate(iso) {
  if (!iso) return '';
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}
function dayNum(iso) {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return Date.UTC(y, m - 1, d) / 86400000;
}
function fmtTime(isoDateTime) {
  const t = new Date(isoDateTime);
  return Number.isNaN(t.getTime()) ? '' : t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function verdictOf(action) { return VERDICT[action] || { label: action, tone: 'history' }; }
function statusOf(s) { return STATUS[s] || { label: s, tone: 'history' }; }
function pill(info) { return h('span', { class: `pill tone-${info.tone}`, text: info.label }); }

function factLabel(f) {
  if (!f) return h('span', { text: 'a fact' });
  return h('span', { class: 'fact' },
    `${f.subject} ${f.attribute} `, h('code', { class: 'value', text: f.value }),
    f.context ? ` (${f.context})` : '');
}

function trustMeter(name) {
  const src = state.sources.find((s) => s.name === name);
  if (!src) return h('span', { text: name || 'Unknown source' });
  return h('span', { class: 'trust' },
    `${src.name}, trust ${src.trust.toFixed(1)}`,
    h('span', { class: 'trust-bar', 'aria-hidden': 'true' },
      h('span', { style: { width: `${src.trust * 100}%` } })));
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.toggle('error', isError);
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 7000 : 3500);
}

async function withBusy(btn, busyLabel, fn) {
  const label = btn.textContent;
  btn.disabled = true;
  btn.setAttribute('aria-busy', 'true');
  btn.textContent = busyLabel;
  try { return await fn(); }
  catch (e) { toast(e.message, true); return undefined; }
  finally {
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
    if (btn.textContent === busyLabel) btn.textContent = label;
  }
}

// ---------- data ----------
async function loadStatic() {
  const [health, sources, scenario] = await Promise.all([
    api('/api/health'), api('/api/sources'), api('/api/demo/scenario'),
  ]);
  state.health = health; state.sources = sources; state.scenario = scenario;
}

async function refresh() {
  const [facts, decisions, review, subjects] = await Promise.all([
    api('/api/facts'), api('/api/decisions?limit=300'), api('/api/review'), api('/api/subjects'),
  ]);
  state.facts = facts;
  state.factsById = new Map(facts.map((f) => [f.id, f]));
  state.decisions = decisions;
  state.review = review;
  state.subjects = subjects;
  renderReviewCount();
  renderSubjectSelects();
  await renderTab();
}

// ---------- header ----------
function renderHealth() {
  const el = $('ai-status');
  const on = state.health && state.health.llm_enabled;
  el.className = `ai-status ${on ? 'on' : 'off'}`;
  el.textContent = on ? `AI reader: ${state.health.llm}` : 'AI reader off: enter facts by hand';
  $('btn-read').disabled = !on;
  $('read-hint').textContent = on
    ? 'The AI turns your sentence into facts. You check them before anything is saved.'
    : 'The AI reader is off (no LLM key configured), so add facts by hand below. The scripted demo works without it.';
  if (!on) $('manual').open = true;
}

// ---------- demo player ----------
function renderPlayer() {
  const total = state.scenario.steps.length;
  const n = state.nextStep;
  const done = n > total;
  $('btn-next').textContent = done ? 'Replay from the start' : (n === 1 ? 'Play statement 1' : `Play statement ${n} of ${total}`);
  const upNext = $('up-next');
  fill(upNext);
  if (done) {
    upNext.append('All statements played. Check the Review tab: memory is waiting for a human on the disputed and flagged facts.');
  } else {
    const s = state.scenario.steps[n - 1];
    upNext.append(`Next, from ${s.source}: `, h('q', { text: s.text }));
    if (n === 1) upNext.append(' Playing it clears memory first.');
  }
  const prog = $('progress');
  fill(prog, ...state.scenario.steps.map((s, i) => {
    const tone = state.stepTones[i];
    const li = h('li', {
      class: [tone ? `played tone-${tone}` : '', i === n - 1 ? 'next' : ''].join(' ').trim(),
      title: `Statement ${i + 1}: ${s.text}`,
    });
    li.append(h('span', { class: 'sr-only', text: `Statement ${i + 1}${tone ? ' played' : ''}` }));
    return li;
  }));
}

async function playNext() {
  const total = state.scenario.steps.length;
  const n = state.nextStep > total ? 1 : state.nextStep;
  await withBusy($('btn-next'), 'Playing…', async () => {
    const out = await api(`/api/demo/step/${n}`, { method: 'POST' });
    if (n === 1) state.stepTones = [];
    state.stepTones[n - 1] = verdictOf(out.results[0].action).tone;
    state.nextStep = n + 1;
    await refresh();
    showVerdict({ step: `Statement ${n} of ${out.total}`, text: out.text, source: out.source, results: out.results });
    renderPlayer();
  });
}

async function playAll() {
  await withBusy($('btn-all'), 'Playing…', async () => {
    const out = await api('/api/demo/load', { method: 'POST' });
    state.stepTones = [];
    for (const r of out.results) {
      if (!state.stepTones[r.step - 1]) state.stepTones[r.step - 1] = verdictOf(r.action).tone;
    }
    state.nextStep = state.scenario.steps.length + 1;
    await refresh();
    showSummary(out);
    renderPlayer();
  });
}

async function clearMemory() {
  await withBusy($('btn-reset'), 'Clearing…', async () => {
    await api('/api/demo/reset', { method: 'POST' });
    state.nextStep = 1;
    state.stepTones = [];
    await refresh();
    fill($('verdict'), h('p', { class: 'verdict-empty', text: 'Memory is empty. Play statement 1 or add your own.' }));
    renderPlayer();
    toast('Memory cleared.');
  });
}

// ---------- verdict (the stage) ----------
function animateVerdict(box) {
  box.classList.remove('enter');
  void box.offsetWidth; // restart the entrance animation
  box.classList.add('enter');
}

function showVerdict({ step, text, source, results }) {
  const box = $('verdict');
  fill(box, 
    step ? h('p', { class: 'v-step', text: step }) : null,
    text ? h('blockquote', { class: 'v-quote', text: `“${text}”` }) : null,
    h('p', { class: 'v-source' }, 'From ', trustMeter(source)),
    results.map(renderResult),
  );
  animateVerdict(box);
}

function renderResult(r) {
  const v = verdictOf(r.action);
  const fact = state.factsById.get(r.fact_id) || state.factsById.get(r.target_fact_id);
  const block = h('div', { class: `v-result tone-${v.tone}` },
    h('p', { class: 'v-word', text: v.label }),
    fact ? h('p', { class: 'v-fact' }, factLabel(fact)) : null,
    h('p', { class: 'v-reason', text: r.reason }));
  if (r.cascade && r.cascade.length) {
    const n = r.cascade.length;
    block.append(h('div', { class: 'ripple' },
      h('p', { class: 'ripple-head', text: `This change flagged ${n} dependent fact${n === 1 ? '' : 's'} for review` }),
      h('ol', null, r.cascade.map((c, i) => h('li', { style: { '--i': i } },
        factLabel(state.factsById.get(c.fact_id)),
        h('span', { class: 'why' }, 'because it depends on ', factLabel(state.factsById.get(c.because_of))))))));
  }
  if (r.warnings && r.warnings.length) {
    block.append(h('ul', { class: 'notes' }, r.warnings.map((w) => h('li', { text: w }))));
  }
  return block;
}

function showSummary(out) {
  const counts = out.summary || {};
  const box = $('verdict');
  fill(box, 
    h('p', { class: 'v-step', text: `All ${state.scenario.steps.length} statements played` }),
    h('p', { class: 'v-quote', text: `${out.results.length} facts processed. Nothing was deleted: every older version is kept with its source and dates.` }),
    h('div', { class: 'summary-grid' }, Object.entries(counts).map(([action, c]) => {
      const v = verdictOf(action);
      return h('span', { class: `pill tone-${v.tone}`, text: `${v.label}: ${c}` });
    })),
    h('p', { class: 'v-reason', style: { marginTop: '1rem' }, text: 'Open the Timeline tab to see how web-01 changed, or Review to settle the disputed and flagged facts.' }),
  );
  animateVerdict(box);
}

// ---------- composer ----------
function renderSources() {
  const sel = $('in-source');
  fill(sel, ...state.sources.map((s) =>
    h('option', { value: s.id, text: `${s.name} (${s.trust.toFixed(1)})` })));
}

const FIELDS = [
  ['subject', 'Subject', 'text', 'web-01'],
  ['attribute', 'Property', 'text', 'python_version'],
  ['value', 'Value', 'text', '3.13'],
  ['context', 'Environment', 'text', 'prod (optional)'],
  ['valid_from', 'True from', 'date', ''],
  ['valid_until', 'Expires on', 'date', ''],
];

function factEditor(fact, idx, { removable }) {
  const id = (k) => `f${idx}-${k}`;
  const input = ([k, label, type, ph]) => h('div', { class: 'field' },
    h('label', { for: id(k), text: label }),
    h('input', {
      id: id(k), type, 'data-key': k, placeholder: ph || null,
      value: fact[k] || '', maxlength: type === 'text' ? (k === 'value' ? 300 : 100) : null,
      required: ['subject', 'attribute', 'value'].includes(k),
    }));
  const box = h('div', { class: 'fact-editor', 'data-idx': idx },
    removable ? h('div', { class: 'fact-editor-head' },
      h('span', { text: `Fact ${idx + 1}` }),
      h('button', { type: 'button', class: 'btn quiet small', onclick: () => removePreview(idx), text: 'Remove' })) : null,
    h('div', { class: 'row' }, input(FIELDS[0]), input(FIELDS[1])),
    h('div', { class: 'row' }, input(FIELDS[2]), input(FIELDS[3])),
    h('div', { class: 'row' }, input(FIELDS[4]), input(FIELDS[5])),
    h('div', { class: 'check' },
      h('input', { type: 'checkbox', id: id('ret'), 'data-key': 'is_retraction', checked: !!fact.is_retraction }),
      h('label', { for: id('ret'), text: 'This says the value is no longer true' })));
  if (fact.depends_on && fact.depends_on.length) {
    box.append(h('p', { class: 'deps' }, 'Depends on: ',
      fact.depends_on.map((d, i) => [i ? ', ' : '', `${d.subject} ${d.attribute}${d.context ? ` (${d.context})` : ''}`])));
  }
  return box;
}

function readEditor(box, base) {
  const f = { ...base };
  for (const el of box.querySelectorAll('[data-key]')) {
    const k = el.dataset.key;
    f[k] = el.type === 'checkbox' ? el.checked : (el.value.trim() || null);
  }
  const missing = ['subject', 'attribute', 'value'].filter((k) => !f[k]);
  if (missing.length) throw new Error(`Fill in ${missing.join(', ')} before saving.`);
  return f;
}

function setComposerError(msg) { $('composer-error').textContent = msg || ''; }

async function readStatement(ev) {
  ev.preventDefault();
  setComposerError('');
  const text = $('in-text').value.trim();
  if (!text) { setComposerError('Type a statement first.'); $('in-text').focus(); return; }
  await withBusy($('btn-read'), 'Reading…', async () => {
    const out = await api('/api/extract', { method: 'POST', body: { text, observed_at: $('in-observed').value || null } });
    state.preview = out.facts;
    state.previewText = text;
    state.previewSource = Number($('in-source').value);
    state.previewObserved = $('in-observed').value || null;
    fill($('preview-notes'), 
      ...out.notes.map((n) => h('li', { text: n })),
      out.cached ? h('li', { text: 'Same statement as before: reused the earlier reading.' }) : null);
    renderPreview();
  });
}

function renderPreview() {
  const list = $('preview-list');
  fill(list, ...state.preview.map((f, i) => factEditor(f, i, { removable: true })));
  $('preview').hidden = state.preview.length === 0;
  if (state.preview.length) list.querySelector('input').focus();
  else setComposerError('No facts found in that statement. Rephrase it or enter the fact by hand.');
}

function removePreview(idx) {
  state.preview = collectPreview(false).filter((_, i) => i !== idx);
  renderPreview();
}

function collectPreview(validate = true) {
  return [...$('preview-list').querySelectorAll('.fact-editor')].map((box, i) => {
    try { return readEditor(box, state.preview[i]); }
    catch (e) { if (validate) throw e; return state.preview[i]; }
  });
}

async function savePreview() {
  setComposerError('');
  let facts;
  try { facts = collectPreview(true); } catch (e) { setComposerError(e.message); return; }
  await withBusy($('btn-save-preview'), 'Saving…', async () => {
    const out = await api('/api/ingest', {
      method: 'POST',
      body: { source_id: state.previewSource, text: state.previewText, observed_at: state.previewObserved, facts },
    });
    const source = state.sources.find((s) => s.id === state.previewSource);
    await refresh();
    showVerdict({ step: 'Your statement', text: state.previewText, source: source && source.name, results: out.results });
    discardPreview();
    $('in-text').value = '';
    toast('Saved to memory.');
    $('verdict').focus({ preventScroll: true });
    $('verdict').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
  });
}

function discardPreview() {
  state.preview = [];
  $('preview').hidden = true;
  fill($('preview-list'));
  fill($('preview-notes'));
}

function renderManualFields() {
  fill($('manual-fields'), factEditor({ valid_from: todayISO() }, 99, { removable: false }));
}

async function saveManual(ev) {
  ev.preventDefault();
  setComposerError('');
  let fact;
  try { fact = readEditor($('manual-fields').querySelector('.fact-editor'), {}); }
  catch (e) { setComposerError(e.message); return; }
  const dep = { subject: $('m-dep-subject').value.trim(), attribute: $('m-dep-attribute').value.trim(), context: $('m-dep-context').value.trim() || null };
  if (dep.subject || dep.attribute) {
    if (!dep.subject || !dep.attribute) { setComposerError('A dependency needs both a subject and a property.'); return; }
    fact.depends_on = [dep];
  }
  const sourceId = Number($('in-source').value);
  const text = `Entered by hand: ${fact.subject} ${fact.attribute} ${fact.is_retraction ? 'is no longer' : '='} ${fact.value}${fact.context ? ` (${fact.context})` : ''}`;
  const btn = ev.submitter || $('form-manual').querySelector('button[type="submit"]');
  await withBusy(btn, 'Saving…', async () => {
    const out = await api('/api/ingest', { method: 'POST', body: { source_id: sourceId, text, observed_at: $('in-observed').value || null, facts: [fact] } });
    const source = state.sources.find((s) => s.id === sourceId);
    await refresh();
    showVerdict({ step: 'Your fact', text, source: source && source.name, results: out.results });
    $('form-manual').reset();
    renderManualFields();
    toast('Saved to memory.');
    $('verdict').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
  });
}

// ---------- tabs ----------
const TABS = ['decisions', 'memory', 'timeline', 'review'];

function selectTab(name, focus = false) {
  state.tab = name;
  for (const t of TABS) {
    const tab = $(`tab-${t}`);
    const on = t === name;
    tab.setAttribute('aria-selected', String(on));
    tab.tabIndex = on ? 0 : -1;
    $(`panel-${t}`).hidden = !on;
    if (on && focus) tab.focus();
  }
  renderTab();
}

function onTabKey(ev) {
  const i = TABS.indexOf(state.tab);
  let next = null;
  if (ev.key === 'ArrowRight') next = TABS[(i + 1) % TABS.length];
  if (ev.key === 'ArrowLeft') next = TABS[(i - 1 + TABS.length) % TABS.length];
  if (ev.key === 'Home') next = TABS[0];
  if (ev.key === 'End') next = TABS[TABS.length - 1];
  if (next) { ev.preventDefault(); selectTab(next, true); }
}

async function renderTab() {
  try {
    if (state.tab === 'decisions') renderDecisions();
    if (state.tab === 'memory') await renderMemory();
    if (state.tab === 'timeline') renderTimeline();
    if (state.tab === 'review') renderReview();
  } catch (e) { toast(e.message, true); }
}

function renderReviewCount() {
  const c = $('review-count');
  c.textContent = String(state.review.length);
  c.hidden = state.review.length === 0;
  c.setAttribute('aria-label', `${state.review.length} waiting`);
}

function renderSubjectSelects() {
  const names = state.subjects.map((s) => s.subject);
  const memSel = $('mem-subject');
  const keep = memSel.value;
  fill(memSel, h('option', { value: '', text: 'All' }), ...names.map((n) => h('option', { value: n, text: n })));
  memSel.value = names.includes(keep) ? keep : '';

  const tl = $('tl-subject');
  if (!names.includes(state.timelineSubject)) {
    const busiest = [...state.subjects].sort((a, b) => b.fact_count - a.fact_count)[0];
    state.timelineSubject = busiest ? busiest.subject : '';
  }
  fill(tl, ...names.map((n) => h('option', { value: n, text: n })));
  tl.value = state.timelineSubject;
}

// decisions
function renderDecisions() {
  const panel = $('panel-decisions');
  if (!state.decisions.length) {
    fill(panel, h('p', { class: 'empty', text: 'No decisions yet. Play the first statement above, or add one of your own.' }));
    return;
  }
  fill(panel, h('ol', { class: 'log', reversed: true }, state.decisions.map((d) => {
    const v = verdictOf(d.action);
    const child = d.method === 'cascade';
    return h('li', { class: child ? 'child' : null },
      h('div', null, pill(v), h('p', { class: 'when', text: [d.source_name || (d.method === 'user' ? 'Reviewer' : ''), fmtTime(d.created_at)].filter(Boolean).join(', ') })),
      h('div', null,
        d.raw_text && !child ? h('p', { class: 'said' }, h('q', { text: d.raw_text })) : null,
        h('p', { class: 'reason', text: d.reason })));
  })));
}

// memory
async function renderMemory() {
  const asOf = $('mem-asof').value;
  const status = $('mem-status').value;
  const subject = $('mem-subject').value;
  let rows = state.facts;
  const note = $('mem-asof-note');
  if (asOf) {
    rows = await api(`/api/facts/as-of?date=${encodeURIComponent(asOf)}`);
    note.hidden = false;
    note.textContent = `Showing what was true on ${fmtDate(asOf)}. Disputed and rejected claims are left out because they were never accepted.`;
  } else {
    note.hidden = true;
  }
  rows = rows.filter((f) => (!status || f.effective_status === status) && (!subject || f.subject === subject));
  const wrap = $('memory-table');
  if (!rows.length) {
    fill(wrap, h('p', { class: 'empty', style: { padding: '1.5rem' },
      text: state.facts.length ? 'No facts match these filters.' : 'Memory is empty. Play the scenario or add a statement.' }));
    return;
  }
  fill(wrap, h('table', null,
    h('thead', null, h('tr', null, ['Subject', 'Property', 'Value', 'Environment', asOf ? 'Status now' : 'Status', 'True', 'Source', 'Reports', 'Confidence']
      .map((t) => h('th', { scope: 'col', text: t })))),
    h('tbody', null, rows.map((f) => {
      const st = statusOf(f.effective_status);
      const until = f.valid_to ? fmtDate(f.valid_to) : (f.valid_until ? `expires ${fmtDate(f.valid_until)}` : 'now');
      return h('tr', { class: `is-${f.effective_status}` },
        h('td', { text: f.subject }),
        h('td', { text: f.attribute }),
        h('td', null, h('code', { class: 'value', text: f.value })),
        h('td', { text: f.context || 'any' }),
        h('td', null, pill(st)),
        h('td', { text: `${fmtDate(f.valid_from)} to ${until}` }),
        h('td', { text: `${f.source_name} (${f.source_trust.toFixed(1)})` }),
        h('td', { class: 'num', text: String(f.evidence_count) }),
        h('td', { class: 'num', text: `${Math.round(f.confidence * 100)}%` }));
    }))));
}

// timeline
function renderTimeline() {
  const box = $('timeline');
  const facts = state.facts.filter((f) => f.subject === state.timelineSubject);
  if (!facts.length) {
    fill(box, h('p', { class: 'empty', text: 'Nothing to draw yet. Play a few statements first.' }));
    return;
  }
  const today = todayISO();
  const ends = facts.map((f) => f.valid_to || f.valid_until || today);
  let lo = Math.min(...facts.map((f) => dayNum(f.valid_from)));
  let hi = Math.max(dayNum(today), ...ends.map(dayNum), ...facts.map((f) => dayNum(f.valid_from)));
  const pad = Math.max(10, (hi - lo) * 0.03);
  lo -= pad; hi += pad;
  const pct = (iso) => ((dayNum(iso) - lo) / (hi - lo)) * 100;

  // month ticks
  const ticks = [];
  const start = new Date((lo + 1) * 86400000);
  let y = start.getUTCFullYear(); let m = start.getUTCMonth() + 1;
  const spanMonths = (hi - lo) / 30;
  const every = spanMonths > 18 ? 3 : spanMonths > 9 ? 2 : 1;
  for (let guard = 0; guard < 60; guard++) {
    if (m > 12) { m = 1; y += 1; }
    const iso = `${y}-${String(m).padStart(2, '0')}-01`;
    if (dayNum(iso) > hi) break;
    if (dayNum(iso) >= lo && (m - 1) % every === 0) ticks.push(iso);
    m += 1;
  }

  const lanes = new Map();
  for (const f of facts) {
    const k = `${f.attribute}|${f.context || ''}`;
    if (!lanes.has(k)) lanes.set(k, []);
    lanes.get(k).push(f);
  }

  const todayMark = () => h('div', { class: 'today', style: { left: `${pct(today)}%` }, 'aria-hidden': 'true' });
  const axis = h('div', { class: 'tl-axis' }, h('div'),
    h('div', { class: 'track' },
      ticks.map((t) => { const [ty, tm] = t.split('-').map(Number); return h('span', { class: 'tick', style: { left: `${pct(t)}%` }, text: `${MONTHS[tm - 1]} ${ty}` }); }),
      h('div', { class: 'today', style: { left: `${pct(today)}%` } }, h('span', { text: 'Today' }))));

  const laneEls = [...lanes.entries()].sort().map(([k, fs]) => {
    const [attr, ctx] = k.split('|');
    const isClaim = (f) => ['disputed', 'rejected'].includes(f.status);
    const claims = fs.filter(isClaim);
    const track = h('div', { class: `track${claims.length ? ' two' : ''}` }, todayMark());
    const geo = fs.map((f) => {
      const end = isClaim(f) ? null : (f.valid_to || f.valid_until || today);
      const left = pct(f.valid_from);
      return { f, end, left, width: end ? Math.max(pct(end) - left, 0.8) : 4 };
    });
    for (const g of geo) {
      const { f, end, left, width } = g;
      const st = statusOf(f.effective_status === 'expired' ? 'historical' : f.status);
      const tone = f.status === 'rejected' ? 'retracted' : st.tone;
      // A short bar with nothing after it in its row shows its label outside the bar.
      const followed = geo.some((o) => o !== g && isClaim(o.f) === isClaim(f) && o.left > left);
      const spill = width < 6 && !followed;
      const desc = `${f.value}: ${statusOf(f.effective_status).label}, from ${fmtDate(f.valid_from)}${end ? ` to ${end === today && !f.valid_to && !f.valid_until ? 'now' : fmtDate(end)}` : ''}, source ${f.source_name}`;
      track.append(h('div', {
        class: `seg tone-${tone}${isClaim(f) ? ' claim' : ''}${!f.valid_to && !f.valid_until && !isClaim(f) ? ' open-end' : ''}${spill ? ' spill' : ''}`,
        style: { left: `${left}%`, width: `${width}%` },
        title: desc, role: 'img', 'aria-label': desc, tabindex: '0',
      }, h('span', { class: 'lbl', text: f.value })));
    }
    return h('div', { class: 'tl-lane' },
      h('div', { class: 'tl-label' }, attr, ctx ? h('span', { class: 'ctx', text: ` (${ctx})` }) : null),
      track);
  });

  fill(box, h('div', { class: 'tl' }, h('div', { class: 'tl-inner' }, axis, laneEls)));
}

// review
function latestReason(factId) {
  const d = state.decisions.find((x) => x.fact_id === factId);
  return d ? d.reason : '';
}

function renderReview() {
  const panel = $('panel-review');
  if (!state.review.length) {
    fill(panel, h('p', { class: 'empty', text: 'Nothing to review. Disputed claims and facts affected by a change appear here for a person to settle.' }));
    return;
  }
  fill(panel, h('div', { class: 'cards' }, state.review.map((f) => {
    const st = statusOf(f.status);
    const disputed = f.status === 'disputed';
    const act = (action) => async (ev) => {
      await withBusy(ev.currentTarget, 'Saving…', async () => {
        const out = await api(`/api/review/${f.id}`, { method: 'POST', body: { action } });
        await refresh();
        showVerdict({ step: 'Review decision', text: null, source: 'Reviewer', results: [out] });
        toast(action === 'accept' ? 'Accepted.' : 'Rejected.');
      });
    };
    return h('article', { class: `card tone-${st.tone}` },
      pill(st),
      h('p', { class: 'card-fact' }, factLabel(f), h('span', { class: 'why', text: `  from ${f.source_name} (trust ${f.source_trust.toFixed(1)})` })),
      h('p', { class: 'card-reason', text: latestReason(f.id) }),
      h('div', { class: 'card-actions' },
        h('div', null,
          h('button', { type: 'button', class: 'btn small', onclick: act('accept'), text: disputed ? 'Accept claim' : 'Still true' }),
          h('small', { text: disputed ? 'Makes it the current fact; the old one becomes history.' : 'Confirms it and clears the flag.' })),
        h('div', null,
          h('button', { type: 'button', class: 'btn small quiet', onclick: act('reject'), text: disputed ? 'Reject claim' : 'No longer true' }),
          h('small', { text: disputed ? 'Keeps it out of memory; it stays in the audit trail.' : 'Retracts it today and flags anything that depends on it.' }))));
  })));
}

// ---------- start ----------
function bind() {
  $('btn-next').addEventListener('click', playNext);
  $('btn-all').addEventListener('click', playAll);
  $('btn-reset').addEventListener('click', clearMemory);
  $('form-read').addEventListener('submit', readStatement);
  $('btn-save-preview').addEventListener('click', savePreview);
  $('btn-discard-preview').addEventListener('click', discardPreview);
  $('form-manual').addEventListener('submit', saveManual);
  for (const t of TABS) $(`tab-${t}`).addEventListener('click', () => selectTab(t));
  document.querySelector('.tabs').addEventListener('keydown', onTabKey);
  for (const id of ['mem-asof', 'mem-status', 'mem-subject']) $(id).addEventListener('change', renderTab);
  $('mem-clear').addEventListener('click', () => { $('mem-asof').value = ''; $('mem-status').value = ''; $('mem-subject').value = ''; renderTab(); });
  $('tl-subject').addEventListener('change', (e) => { state.timelineSubject = e.target.value; renderTab(); });
}

async function init() {
  bind();
  $('in-observed').value = todayISO();
  renderManualFields();
  try {
    await loadStatic();
    renderHealth();
    renderSources();
    renderPlayer();
    await refresh();
  } catch (e) {
    fill($('verdict'), h('p', { class: 'form-error', text: `Can't reach the MemoryMesh server: ${e.message} Start it with "uvicorn backend.app:app --reload".` }));
  }
}

init();
