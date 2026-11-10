// Report flow: Where -> What -> Details -> Done.
// State lives in S; each forward step pushes a history entry so the browser's
// Back button walks the steps and keeps what the resident already entered.
import {
  api, announce, boot, bootFailed, clear, contactList, el, focusHeading,
  leafletReady, makeMap, state, t,
} from './common.js';

const STEPS = ['where', 'what', 'details', 'done'];
const PHOTO_MAX = 3;
const PHOTO_EDGE = 1600;
const PHOTO_BYTES = 2.5 * 1024 * 1024;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const S = {
  step: 'where',
  point: null, // {lat, lng}
  label: null, // address text, when the point came from a search
  resolved: null, // /api/resolve answer
  resolving: false,
  source: null, // {member, scope: 'all' | 'road', roadName}
  services: null,
  servicesError: null,
  servicesLoading: false,
  routing: false,
  routeError: null,
  agency: null, // /api/route answer with action 'agency'
  route: null, // /api/route answer with action 'file'
  routeKey: null,
  form: { description: '', answers: {}, first_name: '', last_name: '', email: '', phone: '' },
  photos: [],
  photoBusy: false,
  photoError: null,
  errors: {},
  submitError: null, // {kind, messages?}
  submitting: false,
  result: null, // {outcome: 'filed' | 'redirected' | 'agency', ...}
};

const $ = (id) => document.getElementById(id);
let map = null;
let marker = null;

// ------------------------------------------------------------------ navigation
function go(step, { push = true } = {}) {
  S.step = step;
  if (push) history.pushState({ hubStep: step }, '');
  show();
}

function show({ focus = true } = {}) {
  for (const s of STEPS) $(`step-${s}`).hidden = s !== S.step;
  renderProgress();
  renderStep();
  renderActionBar();
  if (S.step === 'where' && map) setTimeout(() => map.invalidateSize(), 0);
  if (focus) {
    focusHeading($(`step-${S.step}`));
    const n = STEPS.indexOf(S.step) + 1;
    announce(t('step_of', { n, name: t(`step_${S.step}`) }));
  }
  window.scrollTo({ top: 0, behavior: 'auto' });
}

window.addEventListener('popstate', (e) => {
  let step = (e.state && e.state.hubStep) || 'where';
  if (S.result && step !== 'done') {
    resetAll(); // a finished report is not re-sendable by going back
    step = 'where';
    history.replaceState({ hubStep: 'where' }, '');
  }
  if (step === 'what' && !S.source) step = 'where';
  if (step === 'details' && !S.route) step = S.source ? 'what' : 'where';
  if (step === 'done' && !S.result) step = 'where';
  S.step = step;
  show();
});

function resetAll() {
  Object.assign(S, {
    point: null, label: null, resolved: null, source: null, services: null, servicesError: null,
    agency: null, route: null, routeKey: null, routeError: null,
    form: { description: '', answers: {}, first_name: S.form.first_name, last_name: S.form.last_name, email: S.form.email, phone: S.form.phone },
    photos: [], photoError: null, errors: {}, submitError: null, result: null,
  });
  if (marker && map) { map.removeLayer(marker); marker = null; }
  $('addr').value = '';
  $('addr-status').textContent = '';
  clear($('addr-results')).hidden = true;
}

// ------------------------------------------------------------------ chrome
function renderProgress() {
  const ol = clear($('progress'));
  const idx = STEPS.indexOf(S.step);
  STEPS.forEach((s, i) => {
    const li = el('li', { class: i < idx ? 'done' : '', 'aria-current': i === idx ? 'step' : null }, t(`step_${s}`));
    ol.append(li);
  });
}

function renderActionBar() {
  const bar = $('action-bar');
  const back = $('btn-back');
  const next = $('btn-next');
  next.removeAttribute('form');
  next.type = 'button';
  next.disabled = false;
  next.removeAttribute('aria-disabled');
  bar.hidden = false;
  back.hidden = S.step === 'where';
  next.hidden = false;
  if (S.step === 'where') {
    next.textContent = t('continue');
    const ok = S.resolved && S.resolved.status === 'member' && !S.resolving;
    next.hidden = !ok;
  } else if (S.step === 'what') {
    next.hidden = true;
  } else if (S.step === 'details') {
    next.type = 'submit';
    next.setAttribute('form', 'details-form');
    next.textContent = S.submitting ? t('submitting') : t('submit');
    if (S.submitting || S.photoBusy) { next.disabled = true; next.setAttribute('aria-disabled', 'true'); }
  } else {
    bar.hidden = true;
  }
}

$('btn-back').addEventListener('click', () => history.back());
$('btn-next').addEventListener('click', () => {
  if (S.step === 'where' && S.resolved && S.resolved.status === 'member') {
    chooseSource(S.resolved.member, 'all', null);
  }
});

function renderStep() {
  if (S.step === 'where') renderWhereResult();
  if (S.step === 'what') renderWhat();
  if (S.step === 'details') renderDetails();
  if (S.step === 'done') renderDone();
}

function swatch(color) {
  const s = el('span', { class: 'swatch', 'aria-hidden': 'true' });
  if (color) s.style.background = color;
  return s;
}

function memberById(id) {
  return state.config.members.find((m) => m.id === id) || null;
}

// ------------------------------------------------------------------ where
function setupWhere() {
  const mapNode = $('map');
  if (leafletReady()) {
    map = makeMap(mapNode, state.config, { onClick: (lat, lng) => setPoint(lat, lng, null, { pan: false }) });
  }
  if (!map) {
    mapNode.hidden = true;
    $('map-note').textContent = t('map_unavailable');
    $('map-note').removeAttribute('data-i18n');
  }

  $('search-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const q = $('addr').value.trim();
    const status = $('addr-status');
    const list = clear($('addr-results'));
    list.hidden = true;
    if (q.length < 3) { $('addr').focus(); return; }
    status.textContent = t('address_searching');
    try {
      const data = await api('/api/geocode', { params: { q } });
      const results = data.results || [];
      if (!results.length) {
        status.textContent = t('address_none', { county: state.config.county.name });
        return;
      }
      if (results.length === 1) {
        status.textContent = '';
        setPoint(results[0].lat, results[0].lng, results[0].label, { pan: true, focusResult: true });
        return;
      }
      status.textContent = t('address_results', { n: results.length });
      for (const r of results) {
        list.append(el('li', {}, el('button', {
          type: 'button',
          onclick: () => {
            clear(list).hidden = true;
            status.textContent = '';
            setPoint(r.lat, r.lng, r.label, { pan: true, focusResult: true });
          },
        }, r.label)));
      }
      list.hidden = false;
      list.querySelector('button').focus();
    } catch (err) {
      status.textContent = err.message || t('error_generic');
    }
  });

  $('locate').addEventListener('click', () => {
    const status = $('addr-status');
    if (!navigator.geolocation) { status.textContent = t('location_denied'); return; }
    status.textContent = t('locating');
    navigator.geolocation.getCurrentPosition((pos) => {
      const { latitude, longitude } = pos.coords;
      const [minx, miny, maxx, maxy] = state.config.county.bbox;
      if (latitude < miny || latitude > maxy || longitude < minx || longitude > maxx) {
        status.textContent = t('location_outside', { county: state.config.county.name });
        return;
      }
      status.textContent = '';
      setPoint(latitude, longitude, null, { pan: true, focusResult: true });
    }, () => {
      status.textContent = t('location_denied');
    }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
  });
}

function setPoint(lat, lng, label, { pan = false, focusResult = false } = {}) {
  S.point = { lat: Math.round(lat * 1e6) / 1e6, lng: Math.round(lng * 1e6) / 1e6 };
  S.label = label || null;
  Object.assign(S, { resolved: null, source: null, services: null, agency: null, route: null, routeKey: null, submitError: null });
  if (map) {
    const L = window.L;
    if (!marker) {
      marker = L.marker([lat, lng], {
        draggable: true,
        keyboard: true,
        title: t('pinned_location'),
        alt: t('pinned_location'),
        icon: L.divIcon({ className: 'hub-pin', iconSize: [28, 28], iconAnchor: [14, 34] }),
      }).addTo(map);
      marker.on('dragend', () => {
        const p = marker.getLatLng();
        setPoint(p.lat, p.lng, null, { pan: false });
      });
    } else {
      marker.setLatLng([lat, lng]);
    }
    if (pan) map.setView([lat, lng], Math.max(map.getZoom(), 17));
  }
  resolvePoint(focusResult);
}

async function resolvePoint(focusResult) {
  S.resolving = true;
  const box = clear($('where-result'));
  box.append(el('p', { class: 'card', role: 'status' }, t('checking')));
  renderActionBar();
  const point = S.point;
  try {
    const r = await api('/api/resolve', { params: { lat: point.lat, lng: point.lng } });
    if (S.point !== point) return; // a newer pin won
    S.resolved = r;
  } catch (err) {
    S.resolved = { status: 'error', message: err.message };
  }
  S.resolving = false;
  renderWhereResult();
  renderActionBar();
  const first = $('where-result').querySelector('.card');
  if (first) announce(first.textContent.slice(0, 300));
  if (focusResult && first) { first.setAttribute('tabindex', '-1'); first.focus(); }
}

// A dropped pin has no address; the road it is on (when we know it) and the
// town read better than bare coordinates.
function placeText() {
  if (S.label) return S.label;
  const r = S.resolved || {};
  const road = (r.road && r.road.name) || (r.road_offer && r.road_offer.road_name);
  if (road && r.municipality) return `${t('near')} ${road}, ${r.municipality}`;
  return `${t('pinned_location')} (${S.point.lat.toFixed(5)}, ${S.point.lng.toFixed(5)})`;
}

function placeLine() {
  if (!S.point) return null;
  return el('p', { class: 'place' }, placeText());
}

function renderWhereResult() {
  const box = clear($('where-result'));
  const r = S.resolved;
  if (!r) {
    if (S.resolving) box.append(el('p', { class: 'card', role: 'status' }, t('checking')));
    return;
  }
  const county = state.config.county.name;
  if (r.status === 'error') {
    box.append(el('div', { class: 'card alert alert-error' }, el('p', {}, r.message || t('error_generic'))));
    return;
  }
  if (r.status === 'outside') {
    box.append(el('div', { class: 'card alert alert-warn' },
      placeLine(),
      el('h2', {}, t('outside_title', { county })),
      el('p', {}, t('outside_body', { county }))));
    return;
  }
  if (r.status === 'member') {
    const m = r.member;
    box.append(el('div', { class: 'card alert alert-ok' },
      placeLine(),
      el('p', { class: 'who-line' }, swatch(m.color), ' ', t('handled_by', { town: m.display_name }))));
    return;
  }
  // non-member town
  const nm = r.non_member || {};
  const town = nm.display_name || r.municipality;
  const contacts = [{
    phone: nm.phone,
    url: nm.website,
    label: t('website'),
    email: nm.email,
  }];
  if (nm.tool_url) contacts.push({ url: nm.tool_url, label: t('blocked_tool', { tool: nm.tool_name || nm.tool_url }) });
  const card = el('div', { class: 'card alert alert-warn' },
    placeLine(),
    el('h2', {}, t('blocked_title', { town })),
    el('p', {}, t('blocked_body', { town })),
    contactList(contacts));
  if (nm.note) card.append(el('p', { class: 'muted' }, nm.note));
  box.append(card);
  if (r.road_offer) {
    const o = r.road_offer;
    box.append(el('div', { class: 'card' },
      el('h2', {}, o.road_name ? t('road_offer_title', { road: o.road_name }) : t('road_offer_title_generic')),
      el('p', {}, t('road_offer_body', { owner: o.display_name })),
      el('button', {
        type: 'button', class: 'btn btn-primary btn-block',
        onclick: () => chooseSource(o, 'road', o.road_name),
      }, t('road_offer_button', { owner: o.display_name }))));
  }
}

// ------------------------------------------------------------------ what
function chooseSource(member, scope, roadName) {
  const same = S.source && S.source.member.id === member.id && S.source.scope === scope;
  S.source = { member, scope, roadName };
  S.agency = null;
  S.routeError = null;
  go('what');
  if (!same || !S.services) loadServices();
}

async function loadServices() {
  const src = S.source;
  S.services = null;
  S.servicesError = null;
  S.servicesLoading = true;
  if (S.step === 'what') renderWhat();
  try {
    const data = await api(`/api/services/${encodeURIComponent(src.member.id)}`, { params: { scope: src.scope === 'road' ? 'road' : null } });
    if (S.source !== src) return;
    S.services = data.services || [];
  } catch (err) {
    if (S.source !== src) return;
    S.servicesError = err;
  }
  S.servicesLoading = false;
  if (S.step === 'what') {
    renderWhat();
    announce(S.services ? t('what_count', { n: S.services.length }) : $('what-body').textContent.slice(0, 200));
  }
}

function unavailableText(member, key = 'what_unavailable') {
  return member.phone ? t(key, { town: member.display_name, phone: member.phone }) : t(`${key}_nophone`, { town: member.display_name });
}

function renderWhat() {
  const src = S.source;
  if (!src) return;
  const m = src.member;
  const who = clear($('what-who'));
  // A redirect to a state agency is not "{town} will handle this".
  who.hidden = !!S.agency;
  who.append(swatch(m.color), el('span', {}, src.scope === 'road'
    ? t('road_offer_body', { owner: m.display_name })
    : t('handled_by', { town: m.display_name })));
  const body = clear($('what-body'));

  if (S.agency) {
    body.append(agencyPanel(S.agency, () => { S.agency = null; renderWhat(); focusHeading($('step-what')); }));
    return;
  }
  if (S.servicesLoading || (!S.services && !S.servicesError)) {
    body.append(el('p', { class: 'card', role: 'status' }, t('what_loading', { town: m.display_name })));
    return;
  }
  if (S.servicesError) {
    body.append(el('div', { class: 'card alert alert-error' },
      el('p', {}, S.servicesError.status === 429 ? S.servicesError.message : unavailableText(m)),
      el('button', { type: 'button', class: 'btn btn-secondary', onclick: loadServices }, t('try_again'))));
    return;
  }
  if (S.routeError) {
    body.append(el('div', { class: 'card alert alert-error', role: 'alert' }, el('p', {}, S.routeError)));
  }
  const filterId = 'cat-filter';
  const filter = el('input', { id: filterId, type: 'search', autocomplete: 'off', 'aria-controls': 'cat-list' });
  const countNode = el('p', { class: 'hint', id: 'cat-count', role: 'status' });
  const list = el('ul', { class: 'cat-list', id: 'cat-list' });
  const items = [];
  for (const s of S.services) {
    const btn = el('button', {
      type: 'button', class: 'cat-btn', disabled: S.routing,
      onclick: () => pickService(s),
    }, el('strong', {}, s.service_name), s.description ? el('span', {}, s.description) : null);
    const li = el('li', {}, btn);
    items.push([li, `${s.service_name} ${s.description || ''}`.toLowerCase()]);
    list.append(li);
  }
  filter.addEventListener('input', () => {
    const q = filter.value.trim().toLowerCase();
    let n = 0;
    for (const [li, text] of items) {
      const ok = !q || text.includes(q);
      li.hidden = !ok;
      if (ok) n += 1;
    }
    countNode.textContent = n ? t('what_count', { n }) : t('what_none');
  });
  if (S.services.length > 6) {
    body.append(el('div', { class: 'field' }, el('label', { for: filterId }, t('what_filter')), filter, countNode));
  } else if (!S.services.length) {
    body.append(el('p', { class: 'card' }, t('what_none')));
  }
  if (S.routing) body.append(el('p', { class: 'card', role: 'status' }, t('routing')));
  body.append(list);
}

function agencyPanel(route, onOther) {
  const a = route.agency || {};
  const road = route.road && route.road.name;
  return el('div', { class: 'card alert alert-warn' },
    el('h2', { tabindex: '-1', id: 'agency-h' }, t('agency_title', { agency: a.name })),
    el('p', {}, road ? t('agency_body', { road, agency: a.name }) : t('agency_body_noroad', { agency: a.name })),
    contactList([{ name: a.name, phone: a.phone, url: a.url, note: a.note }]),
    el('p', { class: 'muted' }, t('not_sent')),
    onOther ? el('button', { type: 'button', class: 'btn btn-secondary btn-block', onclick: onOther }, t('agency_other')) : null);
}

async function pickService(service) {
  if (S.routing) return;
  S.routing = true;
  S.routeError = null;
  renderWhat();
  announce(t('routing'));
  try {
    const r = await api('/api/route', {
      method: 'POST',
      body: { lat: S.point.lat, lng: S.point.lng, member: S.source.member.id, service_code: service.service_code },
    });
    S.routing = false;
    if (r.action === 'agency') {
      S.agency = r;
      renderWhat();
      const h = $('agency-h');
      if (h) h.focus();
      announce(t('agency_title', { agency: (r.agency || {}).name }));
      return;
    }
    applyRoute(r, service);
    go('details');
  } catch (err) {
    S.routing = false;
    S.routeError = err.status === 502 && err.body && err.body.member
      ? unavailableText(err.body.member)
      : (err.message || t('error_generic'));
    renderWhat();
    announce(S.routeError);
  }
}

function applyRoute(r, picked) {
  const key = `${r.member.id}|${r.service_code}`;
  if (key !== S.routeKey) S.form.answers = {};
  S.routeKey = key;
  S.route = { ...r, picked };
  S.errors = {};
  S.submitError = null;
}

// ------------------------------------------------------------------ details
function fieldIds(name) {
  return { input: `f-${name}`, hint: `f-${name}-hint`, error: `f-${name}-error` };
}

function errorNode(key) {
  const msg = S.errors[key];
  return msg ? el('p', { class: 'field-error', id: fieldIds(key).error }, msg) : null;
}

function labelNode(forId, text, required) {
  return el('label', { for: forId }, text, ' ', el('span', { class: 'muted' }, required ? t('required') : t('optional')));
}

function attrKey(code) { return `attr-${code.replace(/[^A-Za-z0-9_-]/g, '_')}`; }

function questionField(a) {
  const key = attrKey(a.code);
  const ids = fieldIds(key);
  const err = S.errors[key];
  const hint = a.placeholder ? el('p', { class: 'hint', id: ids.hint }, a.placeholder) : null;
  const desc = [hint ? ids.hint : null, err ? ids.error : null].filter(Boolean).join(' ') || null;
  const value = S.form.answers[a.code];
  const setVal = (v) => { S.form.answers[a.code] = v; };

  if (a.datatype === 'multivaluelist' || (a.datatype === 'singlevaluelist' && a.values.length <= 4)) {
    const multi = a.datatype === 'multivaluelist';
    const chosen = new Set(multi ? (Array.isArray(value) ? value : []) : (value ? [value] : []));
    const fs = el('fieldset', { class: 'field', 'aria-describedby': desc, 'aria-invalid': err ? 'true' : null, id: ids.input, tabindex: '-1' },
      el('legend', {}, a.label, ' ', el('span', { class: 'muted' }, a.required ? t('required') : t('optional'))), hint);
    a.values.forEach((v, i) => {
      const id = `${ids.input}-${i}`;
      const input = el('input', {
        id, type: multi ? 'checkbox' : 'radio', name: ids.input, value: v.key, checked: chosen.has(v.key),
        onchange: () => {
          if (multi) {
            const cur = new Set(Array.isArray(S.form.answers[a.code]) ? S.form.answers[a.code] : []);
            if (input.checked) cur.add(v.key); else cur.delete(v.key);
            setVal([...cur]);
          } else setVal(v.key);
        },
      });
      fs.append(el('div', { class: 'choice-row' }, input, el('label', { for: id, class: 'choice-label' }, v.name)));
    });
    fs.append(errorNode(key));
    return fs;
  }
  let input;
  const common = { id: ids.input, 'aria-describedby': desc, 'aria-invalid': err ? 'true' : null, required: a.required };
  if (a.datatype === 'singlevaluelist') {
    input = el('select', { ...common, onchange: () => setVal(input.value) },
      el('option', { value: '' }, t('select_placeholder')),
      a.values.map((v) => el('option', { value: v.key, selected: value === v.key }, v.name)));
  } else if (a.datatype === 'text') {
    input = el('textarea', { ...common, maxlength: 1000, rows: 3, oninput: () => setVal(input.value) });
    input.value = value || '';
  } else if (a.datatype === 'number') {
    input = el('input', { ...common, type: 'text', inputmode: 'decimal', maxlength: 40, oninput: () => setVal(input.value) });
    input.value = value || '';
  } else if (a.datatype === 'datetime') {
    input = el('input', { ...common, type: 'date', oninput: () => setVal(input.value) });
    input.value = value || '';
  } else {
    input = el('input', { ...common, type: 'text', maxlength: 1000, oninput: () => setVal(input.value) });
    input.value = value || '';
  }
  return el('div', { class: 'field' }, labelNode(ids.input, a.label, a.required), hint, input, errorNode(key));
}

function textField(name, label, type, attrs = {}, hintText = null) {
  const ids = fieldIds(name);
  const err = S.errors[name];
  const hint = hintText ? el('p', { class: 'hint', id: ids.hint }, hintText) : null;
  const input = el('input', {
    id: ids.input, name, type, ...attrs,
    'aria-describedby': [hint ? ids.hint : null, err ? ids.error : null].filter(Boolean).join(' ') || null,
    'aria-invalid': err ? 'true' : null,
    oninput: () => { S.form[name] = input.value; },
  });
  input.value = S.form[name] || '';
  return el('div', { class: 'field' }, labelNode(ids.input, label, false), hint, input, errorNode(name));
}

function renderDetails() {
  const body = clear($('details-body'));
  const r = S.route;
  if (!r) return;
  const m = r.member;
  const limits = state.config.limits;
  const svc = r.service || {};

  const who = el('p', { class: 'who' }, swatch(m.color), el('span', {},
    r.changed && r.reason === 'road_owner'
      ? t('road_rerouted', { owner: m.display_name })
      : t('handled_by', { town: m.display_name })));
  body.append(who);

  body.append(el('div', { class: 'card' }, el('dl', { class: 'summary' },
    el('div', { class: 'summary-row' },
      el('div', {}, el('dt', {}, t('category')), el('dd', {}, svc.service_name || (r.picked && r.picked.service_name) || r.service_code)),
      el('button', { type: 'button', class: 'link-btn', onclick: () => history.back() }, t('change'))),
    el('div', { class: 'summary-row' },
      el('div', {}, el('dt', {}, t('location')), el('dd', {}, placeText())),
      el('button', { type: 'button', class: 'link-btn', onclick: () => history.go(-2) }, t('change'))))));

  const errorKeys = Object.keys(S.errors);
  if (errorKeys.length) {
    const summary = el('div', { class: 'card alert alert-error', id: 'error-summary', tabindex: '-1', role: 'alert' },
      el('h2', { class: 'h3' }, t('errors_title')),
      el('ul', {}, errorKeys.map((k) => el('li', {}, el('a', {
        href: `#${fieldIds(k).input}`,
        onclick: (e) => {
          e.preventDefault();
          const target = document.getElementById(fieldIds(k).input);
          if (target) {
            const focusable = target.matches('fieldset') ? target.querySelector('input') || target : target;
            focusable.focus();
          }
        },
      }, S.errors[k])))));
    body.append(summary);
  }
  if (S.submitError) body.append(submitErrorPanel());

  const form = el('form', { id: 'details-form', novalidate: true });
  form.addEventListener('submit', (e) => { e.preventDefault(); submit(); });

  // description
  const d = fieldIds('description');
  const dErr = S.errors.description;
  const counter = el('p', { class: 'counter', id: 'description-count', 'aria-live': 'off' });
  const ta = el('textarea', {
    id: d.input, name: 'description', rows: 5, maxlength: limits.description_max, required: true,
    'aria-describedby': [d.hint, dErr ? d.error : null].filter(Boolean).join(' '),
    'aria-invalid': dErr ? 'true' : null,
  });
  ta.value = S.form.description;
  const updateCount = () => { counter.textContent = t('description_count', { n: ta.value.length, max: limits.description_max }); };
  ta.addEventListener('input', () => { S.form.description = ta.value; updateCount(); });
  updateCount();
  form.append(el('div', { class: 'field' },
    labelNode(d.input, t('description_label'), true),
    el('p', { class: 'hint', id: d.hint }, t('description_hint', { min: limits.description_min })),
    ta, counter, errorNode('description')));

  // category questions
  const attrs = svc.attributes || [];
  if (attrs.length) {
    const fs = el('fieldset', { class: 'card' }, el('legend', { class: 'h3' }, t('questions', { town: m.display_name })));
    for (const a of attrs) fs.append(questionField(a));
    form.append(fs);
  }

  // photos
  form.append(photosField());

  // contact
  const contact = el('fieldset', { class: 'card' },
    el('legend', { class: 'h3' }, t('contact_title')),
    el('p', { class: 'hint' }, t('contact_hint', { town: m.display_name })),
    el('div', { class: 'grid-2' },
      textField('first_name', t('first_name'), 'text', { autocomplete: 'given-name', maxlength: 100 }),
      textField('last_name', t('last_name'), 'text', { autocomplete: 'family-name', maxlength: 100 })),
    textField('email', t('email'), 'email', { autocomplete: 'email', inputmode: 'email', maxlength: 254, spellcheck: 'false' }, t('email_hint')),
    textField('phone', t('phone'), 'tel', { autocomplete: 'tel', inputmode: 'tel', maxlength: 40 }));
  form.append(contact);
  body.append(form);
}

function photosField() {
  const wrap = el('div', { class: 'card', id: 'photos-field' });
  renderPhotos(wrap);
  return wrap;
}

function renderPhotos(wrap = $('photos-field')) {
  if (!wrap) return;
  clear(wrap);
  const ids = fieldIds('photos');
  const err = S.photoError || S.errors.photos;
  wrap.append(el('h2', { class: 'h3', id: 'photos-h' }, t('photos_label'), ' ', el('span', { class: 'muted' }, t('optional'))));
  wrap.append(el('p', { class: 'hint', id: ids.hint }, t('photos_hint', { max: PHOTO_MAX })));
  if (S.photos.length) {
    const ul = el('ul', { class: 'photos' });
    S.photos.forEach((src, i) => {
      ul.append(el('li', {},
        el('img', { src, alt: t('photo_alt', { n: i + 1 }) }),
        el('button', {
          type: 'button', class: 'remove', 'aria-label': t('photos_remove', { n: i + 1 }),
          onclick: () => {
            S.photos.splice(i, 1);
            S.photoError = null;
            renderPhotos();
            announce(t('photos_hint', { max: PHOTO_MAX }));
            const add = document.getElementById(ids.input);
            if (add) add.focus();
          },
        }, '×')));
    });
    wrap.append(ul);
  }
  if (S.photoBusy) wrap.append(el('p', { class: 'hint', role: 'status' }, t('photos_processing')));
  if (S.photos.length < PHOTO_MAX) {
    const input = el('input', {
      id: ids.input, type: 'file', accept: 'image/jpeg,image/png,image/webp,image/heic,image/heif,image/*',
      multiple: true, class: 'file-input', 'aria-describedby': [ids.hint, err ? ids.error : null].filter(Boolean).join(' '),
    });
    input.addEventListener('change', () => addPhotos([...input.files]));
    wrap.append(input, el('label', { for: ids.input, class: 'btn btn-secondary' }, t('photos_add')));
  }
  if (err) wrap.append(el('p', { class: 'field-error', id: ids.error, role: 'alert' }, err));
}

async function addPhotos(files) {
  S.photoError = null;
  const room = PHOTO_MAX - S.photos.length;
  if (files.length > room) S.photoError = t('photos_too_many', { max: PHOTO_MAX });
  S.photoBusy = true;
  renderPhotos();
  renderActionBar();
  for (const f of files.slice(0, room)) {
    try {
      S.photos.push(await resizePhoto(f));
    } catch (e) {
      S.photoError = t('photos_bad');
    }
  }
  S.photoBusy = false;
  renderPhotos();
  renderActionBar();
  const input = document.getElementById(fieldIds('photos').input);
  if (input) input.focus();
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('decode')); };
    img.src = url;
  });
}

async function resizePhoto(file) {
  if (!file || !/^image\//.test(file.type || 'image/')) throw new Error('type');
  const img = await loadImage(file);
  const scale = Math.min(1, PHOTO_EDGE / Math.max(img.naturalWidth, img.naturalHeight));
  const w = Math.max(1, Math.round(img.naturalWidth * scale));
  const h = Math.max(1, Math.round(img.naturalHeight * scale));
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);
  for (const q of [0.8, 0.65, 0.5]) {
    const uri = canvas.toDataURL('image/jpeg', q);
    if ((uri.length - 23) * 0.75 <= PHOTO_BYTES) return uri;
  }
  throw new Error('size');
}

function validate() {
  const errors = {};
  const limits = state.config.limits;
  const desc = S.form.description.trim();
  if (desc.length < limits.description_min) errors.description = t('description_short', { min: limits.description_min });
  else if (desc.length > limits.description_max) errors.description = t('description_long', { max: limits.description_max });
  for (const a of (S.route.service && S.route.service.attributes) || []) {
    const v = S.form.answers[a.code];
    const empty = v === undefined || v === null || (Array.isArray(v) ? v.length === 0 : String(v).trim() === '');
    if (a.required && empty) errors[attrKey(a.code)] = `${a.label}: ${t('field_required')}`;
    else if (!empty && a.datatype === 'number' && !/^-?\d+([.,]\d+)?$/.test(String(v).trim())) errors[attrKey(a.code)] = `${a.label}: ${t('field_number')}`;
  }
  if (S.form.email.trim() && !EMAIL_RE.test(S.form.email.trim())) errors.email = t('email_bad');
  return errors;
}

function focusErrors() {
  const summary = $('error-summary');
  if (summary) summary.focus();
  else {
    const alert = $('submit-alert');
    if (alert) alert.focus();
  }
}

function serverFieldErrors(fields) {
  const out = {};
  for (const f of fields || []) {
    const name = String(f.field || '');
    if (name.startsWith('attribute:')) out[attrKey(name.slice(10))] = f.message;
    else if (['description', 'email', 'phone', 'first_name', 'last_name', 'photos'].includes(name)) out[name] = f.message;
    else out.description = out.description || f.message;
  }
  return out;
}

async function submit() {
  if (S.submitting || S.photoBusy) return;
  S.errors = validate();
  S.submitError = null;
  if (Object.keys(S.errors).length) {
    renderDetails();
    focusErrors();
    return;
  }
  const r = S.route;
  const answers = {};
  for (const a of (r.service && r.service.attributes) || []) {
    const v = S.form.answers[a.code];
    if (Array.isArray(v)) { if (v.length) answers[a.code] = v; continue; }
    const text = String(v || '').trim();
    if (!text) continue;
    answers[a.code] = a.datatype === 'number' ? text.replace(',', '.') : text;
  }
  const body = {
    lat: S.point.lat,
    lng: S.point.lng,
    member: S.source.member.id,
    service_code: r.picked.service_code,
    target_member: r.member.id,
    target_service_code: r.service_code,
    description: S.form.description.trim(),
    attributes: answers,
    photos: S.photos,
    first_name: S.form.first_name.trim() || null,
    last_name: S.form.last_name.trim() || null,
    email: S.form.email.trim() || null,
    phone: S.form.phone.trim() || null,
    address: S.label,
    language: state.lang,
  };
  S.submitting = true;
  renderActionBar();
  announce(t('submitting'));
  try {
    const res = await api('/api/submit', { method: 'POST', body });
    S.submitting = false;
    S.result = res;
    go('done');
    return;
  } catch (err) {
    S.submitting = false;
    handleSubmitError(err);
  }
  renderDetails();
  renderActionBar();
  focusErrors();
}

function handleSubmitError(err) {
  const b = err.body || {};
  const m = b.member || S.route.member;
  switch (b.outcome) {
    case 'redirected':
    case 'agency':
      S.result = b;
      go('done');
      return;
    case 'route_changed':
      applyRoute(b.route, S.route.picked);
      S.submitError = { text: t('route_changed') };
      return;
    case 'invalid':
      S.errors = serverFieldErrors(b.fields);
      if (!Object.keys(S.errors).length) S.submitError = { text: b.message || t('error_generic') };
      return;
    case 'rejected':
      S.submitError = { text: t('submit_rejected', { town: m.display_name }), list: b.messages || [] };
      return;
    case 'busy':
      S.submitError = { text: t('submit_busy', { town: m.display_name }) };
      return;
    case 'error':
      S.submitError = { text: t('submit_config', { town: m.display_name, phone: m.phone || '' }) };
      return;
    case 'unavailable':
      S.submitError = { text: b.maybe_filed && m.phone ? t('submit_maybe', { town: m.display_name, phone: m.phone }) : unavailableText(m, 'submit_unavailable') };
      return;
    default:
      if (err.status === 422 && b.fields) {
        S.errors = serverFieldErrors(b.fields);
        return;
      }
      if (err.status === 502 && b.member) {
        S.submitError = { text: unavailableText(b.member, 'submit_unavailable') };
        return;
      }
      S.submitError = { text: err.message || t('error_generic') };
  }
}

function submitErrorPanel() {
  const e = S.submitError;
  return el('div', { class: 'card alert alert-error', id: 'submit-alert', tabindex: '-1', role: 'alert' },
    el('p', {}, e.text),
    e.list && e.list.length ? el('ul', {}, e.list.map((x) => el('li', {}, x))) : null);
}

// ------------------------------------------------------------------ done
function renderDone() {
  const body = clear($('done-body'));
  const r = S.result;
  const h = $('done-h');
  h.removeAttribute('data-i18n');
  if (!r) return;
  const another = el('button', {
    type: 'button', class: 'btn btn-secondary btn-block',
    onclick: () => { resetAll(); history.replaceState({ hubStep: 'where' }, ''); S.step = 'where'; show(); },
  }, t('done_another'));

  if (r.outcome === 'filed') {
    const m = r.member;
    h.textContent = t('done_title');
    const ref = el('p', { class: 'ref', id: 'ref' }, r.service_request_id);
    const copy = el('button', {
      type: 'button', class: 'btn btn-secondary',
      onclick: async () => {
        try {
          await navigator.clipboard.writeText(r.service_request_id);
          copy.textContent = t('done_copied');
          announce(t('done_copied'));
        } catch (e) { /* clipboard blocked: the number is on screen */ }
      },
    }, t('done_copy'));
    body.append(el('div', { class: 'card alert alert-ok' },
      el('p', { class: 'who-line' }, swatch(m.color), ' ', t('done_body', { town: m.display_name })),
      el('p', { class: 'muted' }, t('done_ref')),
      ref,
      el('div', { class: 'stack' },
        el('a', { class: 'btn btn-primary', href: r.track_url, target: '_blank', rel: 'noopener' }, t('done_track', { town: m.display_name })),
        navigator.clipboard ? copy : null),
      el('p', { class: 'hint' }, t('done_save', { town: m.display_name }))));
    if (r.notice) body.append(el('div', { class: 'card' }, el('p', {}, t('done_notice', { town: m.display_name }), ' ', r.notice)));
    body.append(another);
    return;
  }
  if (r.outcome === 'agency') {
    h.textContent = t('redirect_title');
    body.append(agencyPanel(r, null), another);
    return;
  }
  // redirected by the town's own rules
  const m = r.member || {};
  h.textContent = t('redirect_title');
  const card = el('div', { class: 'card alert alert-warn' },
    el('p', {}, t('redirect_body', { town: m.display_name })));
  if (r.message) card.append(el('p', {}, r.message));
  if (r.contacts && r.contacts.length) {
    card.append(el('p', { class: 'h3' }, t('redirect_contacts')), contactList(r.contacts));
  }
  card.append(el('p', { class: 'muted' }, m.phone ? t('redirect_fallback', { town: m.display_name, phone: m.phone }) : t('not_sent')));
  if (m.phone) card.append(contactList([{ phone: m.phone }]));
  body.append(card, another);
}

// ------------------------------------------------------------------ boot
function renderAll() {
  show({ focus: false });
}

let started = false;
boot('report', () => {
  if (!started) {
    started = true;
    history.replaceState({ hubStep: 'where' }, '');
    setupWhere();
  }
  if (marker) marker.options.title = t('pinned_location');
  renderAll();
}).catch(bootFailed);
