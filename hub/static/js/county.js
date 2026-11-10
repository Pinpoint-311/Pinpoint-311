// County view: what each sharing town has open, with filters, map and list.
import { api, announce, boot, bootFailed, clear, el, fmtDate, leafletReady, makeMap, state, t } from './common.js';

const $ = (id) => document.getElementById(id);
const PAGE = 25;
let data = null;
let loading = false;
let error = null;
let shown = PAGE;
let map = null;
let layer = null;
const filters = { towns: new Set(), category: '', status: '', from: '', to: '' };

function memberColor(id) {
  const m = state.config.members.find((x) => x.id === id);
  return m ? m.color : '#6366f1';
}
function memberName(id) {
  const m = state.config.members.find((x) => x.id === id);
  return m ? m.display_name : id;
}
function swatch(color) {
  const s = el('span', { class: 'swatch', 'aria-hidden': 'true' });
  s.style.background = color;
  return s;
}
function statusLabel(s) { return t(`status_${s}`); }

function readUrl() {
  const p = new URLSearchParams(location.search);
  filters.towns = new Set((p.get('towns') || '').split(',').filter(Boolean));
  filters.category = p.get('category') || '';
  filters.status = p.get('status') || '';
  filters.from = p.get('from') || '';
  filters.to = p.get('to') || '';
}

function writeUrl() {
  const p = new URLSearchParams();
  if (filters.towns.size) p.set('towns', [...filters.towns].join(','));
  for (const k of ['category', 'status', 'from', 'to']) if (filters[k]) p.set(k, filters[k]);
  const qs = p.toString();
  history.replaceState(null, '', qs ? `/county?${qs}` : '/county');
}

function renderFilters() {
  const active = filters.towns.size + ['category', 'status', 'from', 'to'].filter((k) => filters[k]).length;
  $('filters-active').textContent = active ? t('filters_active', { n: active }) : '';
  const boxes = clear($('town-boxes'));
  for (const m of state.config.members) {
    const id = `town-${m.id}`;
    const input = el('input', { type: 'checkbox', id, value: m.id, checked: filters.towns.has(m.id) });
    input.addEventListener('change', () => {
      if (input.checked) filters.towns.add(m.id); else filters.towns.delete(m.id);
    });
    boxes.append(el('label', { class: 'check', for: id }, input, swatch(m.color), m.display_name));
  }
  const cat = clear($('f-category'));
  cat.append(el('option', { value: '' }, t('filter_any')));
  const cats = (data && data.categories) || [];
  for (const c of cats) cat.append(el('option', { value: c, selected: c === filters.category }, c));
  if (filters.category && !cats.includes(filters.category)) cat.append(el('option', { value: filters.category, selected: true }, filters.category));
  const st = clear($('f-status'));
  st.append(el('option', { value: '' }, t('filter_any')));
  for (const s of ['open', 'in_progress', 'closed']) st.append(el('option', { value: s, selected: s === filters.status }, statusLabel(s)));
  $('f-from').value = filters.from;
  $('f-to').value = filters.to;
}

async function load() {
  loading = true;
  error = null;
  $('county-status').textContent = t('loading');
  try {
    data = await api('/api/overview', {
      params: {
        towns: [...filters.towns].join(','), category: filters.category, status: filters.status,
        from: filters.from, to: filters.to,
      },
    });
  } catch (err) {
    error = err.message || t('error_generic');
    data = null;
  }
  loading = false;
  shown = PAGE;
  render();
  $('county-status').textContent = error || (data ? t('requests_count', { n: data.counts.total }) : '');
  announce($('county-status').textContent);
}

function renderTowns() {
  const box = clear($('town-states'));
  if (!data) return;
  for (const m of data.members) {
    const badge = el('span', { class: `badge badge-${m.state}` }, t(`state_${m.state}`));
    const card = el('div', { class: 'card town-card' },
      el('div', { class: 'town-head' }, el('span', { class: 'name' }, swatch(m.color), m.display_name), badge));
    if (m.state === 'ok') card.append(el('span', { class: 'muted' }, t('requests_count', { n: m.count })));
    if (m.state === 'ok' && m.truncated) card.append(el('span', { class: 'muted' }, t('state_truncated')));
    if (m.state === 'not_shared') card.append(el('p', { class: 'muted' }, t('state_not_shared_body', { town: m.display_name })));
    if (m.state === 'unavailable') card.append(el('p', { class: 'muted' }, t('state_unavailable_body', { town: m.display_name })));
    if (m.state === 'misconfigured') card.append(el('p', { class: 'muted' }, t('state_misconfigured_body')));
    box.append(card);
  }
}

function bars(title, entries, labelFn) {
  const max = Math.max(1, ...entries.map(([, n]) => n));
  const ul = el('ul', { class: 'bars' });
  for (const [k, n] of entries) {
    const fill = el('i');
    fill.style.width = `${Math.round((n / max) * 100)}%`;
    ul.append(el('li', {}, el('span', { class: 'label' }, labelFn(k)), el('b', {}, String(n)),
      el('span', { class: 'bar', 'aria-hidden': 'true' }, fill)));
  }
  return el('section', { class: 'card' }, el('h2', { class: 'h3' }, title), entries.length ? ul : el('p', { class: 'muted' }, '—'));
}

function renderCounts() {
  const box = clear($('counts'));
  if (!data) return;
  const c = data.counts;
  box.append(el('section', { class: 'card' },
    el('h2', { class: 'h3' }, `${t('total')}: ${c.total}`),
    el('div', { class: 'stat-row' }, ['open', 'in_progress', 'closed'].map((s) =>
      el('div', { class: 'stat' }, el('b', {}, String(c.by_status[s] || 0)), el('span', {}, statusLabel(s)))))));
  box.append(bars(t('by_town'), Object.entries(c.by_town).sort((a, b) => b[1] - a[1]), memberName));
  box.append(bars(t('by_category'), Object.entries(c.by_category).slice(0, 12), (k) => k));
}

function renderMap() {
  if (!map) return;
  const L = window.L;
  if (layer) map.removeLayer(layer);
  layer = L.layerGroup();
  if (data) {
    for (const r of data.requests) {
      if (r.lat === null || r.long === null) continue;
      const color = memberColor(r.member);
      const popup = el('div', {},
        el('strong', {}, r.service_name), el('br'),
        `${memberName(r.member)} · ${statusLabel(r.status)}`, el('br'),
        r.address ? el('span', {}, r.address) : null, r.address ? el('br') : null,
        el('a', { href: r.url, target: '_blank', rel: 'noopener' }, t('view_on', { town: memberName(r.member) })));
      L.circleMarker([r.lat, r.long], {
        radius: 6, color: '#ffffff', weight: 1.5, fillColor: color, fillOpacity: r.status === 'closed' ? 0.45 : 0.95,
      }).bindPopup(popup).addTo(layer);
    }
  }
  layer.addTo(map);
}

function renderList() {
  const box = clear($('req-list'));
  if (loading && !data) { box.append(el('p', { role: 'status' }, t('loading'))); return; }
  if (error) { box.append(el('p', { class: 'alert card alert-error' }, error)); return; }
  if (!data || !data.requests.length) { box.append(el('p', { class: 'muted' }, t('list_empty'))); return; }
  const ul = el('ul', { class: 'req-list' });
  for (const r of data.requests.slice(0, shown)) {
    const town = memberName(r.member);
    ul.append(el('li', { class: 'req' },
      el('div', { class: 'req-top' },
        el('strong', {}, r.service_name),
        el('span', { class: `badge badge-${r.status}` }, statusLabel(r.status))),
      el('span', { class: 'meta' }, swatch(memberColor(r.member)), ' ', town, ' · ', fmtDate(r.requested), ' · ', r.id),
      el('span', { class: 'meta' }, r.address || (r.lat !== null ? '' : t('no_location'))),
      el('a', { href: r.url, target: '_blank', rel: 'noopener' }, t('view_on', { town }))));
  }
  box.append(ul);
  if (data.requests.length > shown) {
    box.append(el('button', {
      type: 'button', class: 'btn btn-secondary btn-block',
      onclick: () => {
        const firstNew = shown;
        shown += PAGE;
        renderList();
        const link = $('req-list').querySelectorAll('.req a')[firstNew];
        if (link) link.focus();
      },
    }, t('list_more')));
  }
}

function render() {
  renderFilters();
  renderTowns();
  renderCounts();
  renderMap();
  renderList();
  const intro = document.querySelector('[data-i18n="county_intro"]');
  if (intro) intro.textContent = t('county_intro', { days: state.config.overview_days });
}

let started = false;
boot('county', () => {
  if (!started) {
    started = true;
    readUrl();
    // Open on wide screens; on a phone the filters would push the results a screen down.
    if (window.matchMedia('(min-width: 640px)').matches) $('filters-box').open = true;
    if (leafletReady()) map = makeMap($('county-map'), state.config);
    if (!map) $('county-map').closest('.map-card').hidden = true;
    $('filters').addEventListener('submit', (e) => {
      e.preventDefault();
      filters.category = $('f-category').value;
      filters.status = $('f-status').value;
      filters.from = $('f-from').value;
      filters.to = $('f-to').value;
      writeUrl();
      load();
    });
    $('f-reset').addEventListener('click', () => {
      filters.towns.clear();
      Object.assign(filters, { category: '', status: '', from: '', to: '' });
      writeUrl();
      load();
    });
    render();
    load();
    return;
  }
  render();
}).catch(bootFailed);
