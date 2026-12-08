// Shared helpers for the Governance pages (Security Guardrails, Evaluators).

export const $ = (sel, root) => (root || document).querySelector(sel);
export const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

export function fmt(n, digits = 0) {
    if (n == null || Number.isNaN(Number(n))) return '–';
    return Number(n).toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function pct(n, digits = 0) {
    if (n == null || Number.isNaN(Number(n))) return '–';
    return `${(Number(n) * 100).toFixed(digits)}%`;
}

export function money(n) {
    if (n == null) return '–';
    return `$${Number(n).toFixed(Number(n) < 1 ? 4 : 2)}`;
}

export function when(iso) {
    if (!iso) return '–';
    const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`);
    return d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
}

/** JSON request through base.html's authFetch; throws Error(message) on failure. */
export async function api(url, options = {}) {
    const opts = { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } };
    if (opts.body && typeof opts.body !== 'string' && !(opts.body instanceof FormData)) opts.body = JSON.stringify(opts.body);
    if (opts.body instanceof FormData) delete opts.headers['Content-Type'];
    // eslint-disable-next-line no-undef
    const res = await authFetch(url, opts);
    let data = {};
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok) {
        const err = new Error(data.message || data.error || `Request failed (${res.status})`);
        err.status = res.status;
        throw err;
    }
    return data;
}

export function toast(message, isError = false) {
    const el = document.getElementById('gvToast');
    if (!el) return;
    el.textContent = message;
    el.style.color = isError ? '#F48771' : 'var(--text-primary)';
    el.style.display = 'block';
    clearTimeout(el._timer);
    el._timer = setTimeout(() => { el.style.display = 'none'; }, 4500);
}

export function lines(value) {
    return String(value || '').split('\n').map((s) => s.trim()).filter(Boolean);
}

export function accessMessage(err) {
    return err && err.status === 403
        ? 'Only company admins and superadmins can open Governance.'
        : (err && err.message) || 'Something went wrong.';
}
