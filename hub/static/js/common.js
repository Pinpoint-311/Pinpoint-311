// Shared helpers: config, i18n, DOM building (never innerHTML with data), API, map.
import { STRINGS } from './strings.js';

export const state = { config: null, lang: 'en' };

function storageGet(key) {
  try { return window.localStorage.getItem(key); } catch (e) { return null; }
}
function storageSet(key, value) {
  try { window.localStorage.setItem(key, value); } catch (e) { /* private mode */ }
}

export function t(key, vars = {}) {
  const overrides = (state.config && state.config.strings) || {};
  const table = { ...STRINGS.en, ...(overrides.en || {}), ...(STRINGS[state.lang] || {}), ...(overrides[state.lang] || {}) };
  let s = table[key];
  if (s === undefined) s = key;
  return s.replace(/\{(\w+)\}/g, (m, name) => (vars[name] !== undefined && vars[name] !== null ? String(vars[name]) : m));
}

/** el('p', {class: 'x', text: 'hi'}, child, ...) */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') node.textContent = v;
    else if (k === 'class') node.className = v;
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, '');
    else node.setAttribute(k, String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function safeUrl(u) {
  return typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null;
}

export function telHref(phone) {
  const digits = String(phone || '').replace(/[^0-9+]/g, '');
  return digits ? `tel:${digits}` : null;
}

let liveTimer = null;
export function announce(message) {
  const live = document.getElementById('live');
  if (!live) return;
  live.textContent = '';
  clearTimeout(liveTimer);
  liveTimer = setTimeout(() => { live.textContent = message; }, 50);
}

export function focusHeading(container) {
  const h = container.querySelector('h1, h2');
  if (h) {
    h.setAttribute('tabindex', '-1');
    h.focus({ preventScroll: false });
  }
}

export class ApiError extends Error {
  constructor(status, body) {
    super((body && body.message) || `HTTP ${status}`);
    this.status = status;
    this.body = body || {};
  }
}

export async function api(path, { method = 'GET', body, params } = {}) {
  let url = path;
  if (params) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') qs.set(k, v);
    const s = qs.toString();
    if (s) url += `?${s}`;
  }
  let resp;
  try {
    resp = await fetch(url, {
      method,
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin',
    });
  } catch (e) {
    throw new ApiError(0, { error: 'network', message: t('error_network') });
  }
  let data = null;
  try { data = await resp.json(); } catch (e) { data = null; }
  if (!resp.ok) {
    if (resp.status === 429) {
      const seconds = (data && data.retry_after) || resp.headers.get('Retry-After') || 60;
      throw new ApiError(429, { error: 'rate_limited', message: t('error_rate', { seconds }), retry_after: seconds });
    }
    throw new ApiError(resp.status, data);
  }
  return data;
}

function applyStaticStrings(root = document) {
  root.querySelectorAll('[data-i18n]').forEach((n) => { n.textContent = t(n.dataset.i18n, i18nVars()); });
  root.querySelectorAll('[data-i18n-placeholder]').forEach((n) => { n.setAttribute('placeholder', t(n.dataset.i18nPlaceholder, i18nVars())); });
  root.querySelectorAll('[data-i18n-aria-label]').forEach((n) => { n.setAttribute('aria-label', t(n.dataset.i18nAriaLabel, i18nVars())); });
}

export function i18nVars() {
  const c = state.config;
  const firstTown = c && c.members.find((m) => !m.is_county);
  return {
    county: c ? c.county.name : '',
    town: firstTown ? firstTown.display_name : '',
    days: c ? c.overview_days : 90,
    max: 3,
  };
}

/** Load config, set up header, banner, language. Calls render() on language change. */
export async function boot(page, render) {
  const config = await api('/api/config');
  state.config = config;
  const langs = config.county.languages && config.county.languages.length ? config.county.languages : ['en'];
  const stored = storageGet('hub.lang');
  const browser = (navigator.language || 'en').slice(0, 2).toLowerCase();
  state.lang = langs.includes(stored) ? stored : (langs.includes(browser) ? browser : langs[0]);
  document.documentElement.lang = state.lang;

  const banner = document.getElementById('demo-banner');
  if (banner && config.county.demo_banner) {
    banner.textContent = config.county.demo_banner;
    banner.hidden = false;
  }
  document.querySelectorAll(`[data-nav="${page}"]`).forEach((a) => a.setAttribute('aria-current', 'page'));

  const select = document.getElementById('lang-select');
  if (select) {
    clear(select);
    for (const code of langs) select.append(el('option', { value: code, text: (STRINGS[code] || {}).lang_name || code }));
    select.value = state.lang;
    if (langs.length < 2) select.closest('.lang').hidden = true;
    select.addEventListener('change', () => {
      state.lang = select.value;
      storageSet('hub.lang', state.lang);
      document.documentElement.lang = state.lang;
      applyStaticStrings();
      document.title = pageTitle(page);
      render();
    });
  }
  applyStaticStrings();
  document.title = pageTitle(page);
  render();
}

function pageTitle(page) {
  const site = t('site_title', i18nVars());
  const part = { report: t('nav_report'), find: t('nav_find'), county: t('nav_county') }[page];
  return part ? `${part} · ${site}` : site;
}

export function bootFailed(err) {
  const main = document.getElementById('main');
  if (!main) return;
  clear(main);
  main.append(el('div', { class: 'card alert alert-error', role: 'alert' },
    el('p', { text: (err && err.message) || 'This page could not load. Please refresh.' })));
}

// ---- map helpers ---------------------------------------------------------
export function leafletReady() {
  return typeof window.L !== 'undefined' && window.L && typeof window.L.map === 'function';
}

export function makeMap(node, config, { onClick } = {}) {
  if (!leafletReady()) return null;
  const L = window.L;
  const [minx, miny, maxx, maxy] = config.county.bbox;
  const bounds = L.latLngBounds([miny, minx], [maxy, maxx]);
  const map = L.map(node, {
    center: config.county.center,
    zoom: config.county.zoom,
    minZoom: 9,
    maxBounds: bounds.pad(0.3),
    maxBoundsViscosity: 0.8,
    zoomControl: true,
    attributionControl: true,
  });
  map.attributionControl.setPrefix('Leaflet');
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    attribution: 'Tiles &copy; Esri',
  }).addTo(map);
  if (onClick) map.on('click', (e) => onClick(e.latlng.lat, e.latlng.lng));
  fetch('/api/municipalities', { credentials: 'same-origin' })
    .then((r) => (r.ok ? r.json() : null))
    .then((geo) => {
      if (!geo) return;
      L.geoJSON(geo, {
        interactive: false,
        style: (f) => {
          const p = f.properties || {};
          if (p.status === 'member') {
            return { color: p.color || '#6366f1', weight: 2, opacity: 0.9, fillColor: p.color || '#6366f1', fillOpacity: 0.12 };
          }
          return { color: '#64748b', weight: 1.5, opacity: 0.8, dashArray: '4 4', fillColor: '#94a3b8', fillOpacity: 0.08 };
        },
      }).addTo(map);
    })
    .catch(() => {});
  return map;
}

export function contactList(contacts) {
  // contacts: [{name, phone, email, url, label}]
  const ul = el('ul', { class: 'contacts' });
  for (const c of contacts) {
    const items = [];
    if (c.name) items.push(el('strong', { class: 'contact-name', text: c.name }));
    const links = el('div', { class: 'contact-links' });
    if (c.phone && telHref(c.phone)) links.append(el('a', { class: 'btn btn-secondary', href: telHref(c.phone), text: t('call', { phone: c.phone }) }));
    if (c.url && safeUrl(c.url)) links.append(el('a', { class: 'btn btn-secondary', href: safeUrl(c.url), rel: 'noopener', target: '_blank', text: c.label || t('website') }));
    if (c.email && /^[^\s@]+@[^\s@]+$/.test(c.email)) links.append(el('a', { class: 'btn btn-secondary', href: `mailto:${c.email}`, text: t('email_link', { email: c.email }) }));
    if (links.childNodes.length) items.push(links);
    if (c.note) items.push(el('p', { class: 'muted', text: c.note }));
    if (items.length) ul.append(el('li', {}, items));
  }
  return ul;
}

export function fmtDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  try {
    return new Intl.DateTimeFormat(state.lang, { year: 'numeric', month: 'short', day: 'numeric' }).format(d);
  } catch (e) {
    return d.toISOString().slice(0, 10);
  }
}
