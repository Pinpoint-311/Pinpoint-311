// Find my request: reference number -> the town's own tracking page.
import { api, announce, boot, bootFailed, clear, el, t } from './common.js';

const $ = (id) => document.getElementById(id);
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$/;
let last = null; // {kind, data}

function showError(msg) {
  const input = $('find-id');
  const err = $('find-error');
  if (msg) {
    err.textContent = msg;
    err.hidden = false;
    input.setAttribute('aria-invalid', 'true');
  } else {
    err.textContent = '';
    err.hidden = true;
    input.removeAttribute('aria-invalid');
  }
}

function renderResult() {
  const box = clear($('find-result'));
  if (!last) return;
  if (last.kind === 'found') {
    const m = last.data.member;
    const card = el('div', { class: 'card alert alert-ok', tabindex: '-1', id: 'find-card' },
      el('p', { class: 'ref' }, last.data.service_request_id),
      el('p', {}, t('find_found', { town: m.display_name })),
      el('a', { class: 'btn btn-primary btn-block', href: last.data.track_url, target: '_blank', rel: 'noopener' },
        t('find_open', { town: m.display_name })));
    box.append(card);
  } else if (last.kind === 'missing') {
    box.append(el('div', { class: 'card alert alert-warn', tabindex: '-1', id: 'find-card' }, el('p', {}, t('find_missing'))));
  } else {
    box.append(el('div', { class: 'card alert alert-error', tabindex: '-1', id: 'find-card' }, el('p', {}, last.message)));
  }
}

async function lookup(id) {
  showError(null);
  if (!ID_RE.test(id)) {
    showError(t('find_bad'));
    $('find-id').focus();
    return;
  }
  clear($('find-result')).append(el('p', { class: 'card', role: 'status' }, t('loading')));
  try {
    const data = await api('/api/find', { params: { id } });
    last = { kind: 'found', data };
  } catch (err) {
    last = err.status === 404 ? { kind: 'missing' } : { kind: 'error', message: err.message || t('error_generic') };
  }
  renderResult();
  const card = $('find-card');
  if (card) { card.focus(); announce(card.textContent.slice(0, 300)); }
}

boot('find', () => { renderResult(); if (!$('find-error').hidden) showError(t('find_bad')); }).then(() => {
  $('find-form').addEventListener('submit', (e) => {
    e.preventDefault();
    lookup($('find-id').value.trim());
  });
  const pre = new URLSearchParams(location.search).get('id');
  if (pre) {
    $('find-id').value = pre.slice(0, 64);
    lookup(pre.trim());
  }
}).catch(bootFailed);
