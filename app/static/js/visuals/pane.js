/**
 * Saarthi visual pane - the interactive visuals under a chat answer.
 *
 *   Inline card   tabs (each named for the question it answers), measure
 *                 toggle, active-filter chips, coverage notes, the chart,
 *                 Top-N control and an "Explore" button.
 *   Explore       full-screen panel over the chat: slicers for every
 *                 dimension and the period, KPI totals, the same tabs at a
 *                 larger size, and exports (filtered Excel, CSV, PNG).
 *
 * Both share one filter store, so a filter set in Explore stays on the card.
 * Clicking a bar / cell / slice / point filters every tab to that value
 * (Ctrl/Cmd-click adds to the selection; clicking again clears).
 *
 * Persistence: chat history is saved as HTML, so the card's root carries
 * the bundle (and the rows, when small) in data attributes; `rehydrate()`
 * redraws it. Larger results are fetched again from the saved export.
 *
 * Public API: window.SaarthiVisuals.mount(container, payload) / .rehydrate(root)
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});
    const F = () => SV.format;
    const E = () => SV.engine;

    const ATTR_BUNDLE = 'data-sv-bundle';
    const ATTR_ROWS = 'data-sv-rows';
    const ATTR_EXPORT = 'data-sv-export';
    const ATTR_QUESTION = 'data-sv-question';
    // Rows kept inside the saved chat HTML up to this size; beyond it they
    // are fetched from the saved export when the chat is reopened.
    const MAX_EMBEDDED_ROWS_CHARS = 200000;
    const TOP_N_CHOICES = [5, 10, 20, 0];   // 0 = all
    const SLICER_LIMIT = 100;
    const MAX_KPIS = 4;
    const UNITS_EVENT = 'saarthi-visual-units';

    const esc = (t) => F().esc(t);

    function fill(template, measureLabel, topText) {
        return String(template || '').replace(/\{measure\}/g, measureLabel).replace(/\{top\}/g, topText || '');
    }

    function download(blob, filename) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = filename;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function slug(text) {
        return (String(text || 'results').replace(/[^A-Za-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 40)) || 'results';
    }

    function csvCell(v) {
        if (v === null || v === undefined) return '';
        let s = typeof v === 'object' ? JSON.stringify(v) : String(v);
        if (/^[=+\-@\t\r]/.test(s) && !/^-?\d/.test(s)) s = "'" + s;   // no live formulas in Excel
        return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    }

    // =====================================================================
    class Pane {
        constructor(root, payload) {
            this.root = root;
            this.bundle = payload.bundle;
            this.rows = payload.rows || [];
            this.exportId = payload.exportId || null;
            this.question = payload.question || '';
            this.prep = E().prepare(this.rows, this.bundle);
            this.store = new SV.Store(this.bundle);
            this.colorFor = SV.charts.colorMaps(this.prep, this.bundle);
            this.viewsById = {};
            this.bundle.views.forEach((v) => { this.viewsById[v.id] = v; });
            if (!this.viewsById[this.store.state.view]) this.store.state.view = this.bundle.views[0].id;
            this.inline = new Surface(this, root, 'inline');
            this.explore = null;
            this.unsubscribe = this.store.subscribe(() => this.renderAll());
            this.onUnits = () => this.renderAll();
            window.addEventListener(UNITS_EVENT, this.onUnits);
            this.inline.render();
        }

        renderAll() {
            if (!this.root.isConnected && !this.explore) { this.destroy(); return; }
            this.inline.render();
            if (this.explore) this.explore.render();
        }

        destroy() {
            this.unsubscribe();
            window.removeEventListener(UNITS_EVENT, this.onUnits);
            this.inline.dispose();
            if (this.explore) this.explore.close();
        }

        filtered(except) {
            const s = this.store.state;
            return E().applyFilters(this.prep.records, { values: s.values, period: s.period }, except);
        }

        measureCol(name) {
            return this.prep.cols[name] || { name, label: name, aggregation: 'sum', format: 'number' };
        }

        openExplore(trigger) {
            if (this.explore) return;
            this.explore = new Surface(this, null, 'explore', trigger);
            this.explore.render();
        }

        /** Apply chart-click actions as one change. */
        applyClick(actions, additive) {
            if (!actions || !actions.length) return;
            const s = this.store.state;
            const values = Object.assign({}, s.values);
            let period = s.period;
            actions.forEach((a) => {
                if (a.period) {
                    period = period.from === a.period && period.to === a.period ? { from: null, to: null } : { from: a.period, to: a.period };
                    return;
                }
                const current = values[a.column] || new Set();
                let next;
                if (additive) {
                    next = new Set(current);
                    if (next.has(a.value)) next.delete(a.value); else next.add(a.value);
                } else {
                    next = current.size === 1 && current.has(a.value) ? new Set() : new Set([a.value]);
                }
                if (next.size) values[a.column] = next; else delete values[a.column];
            });
            this.store.set({ values, period }, 'filters');
        }

        // ---------------- exports ----------------
        async exportExcel(btn) {
            const records = this.filtered();
            const label = btn.textContent;
            btn.disabled = true; btn.textContent = 'Preparing…';
            try {
                if (!this.exportId || typeof window.authFetch !== 'function') { this.exportCsv(); return; }
                const filteredOnly = this.store.hasFilters();
                const url = `/api/export/results/${encodeURIComponent(this.exportId)}` + (filteredOnly ? '/filtered' : '');
                const res = await window.authFetch(url, filteredOnly ? {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ row_indices: records.map((r) => r.i), filter_summary: this.store.summary(this.bundle) }),
                } : {});
                if (!res.ok) {
                    btn.textContent = res.status === 404 ? 'Expired – use CSV' : 'Failed – retry';
                    setTimeout(() => { btn.textContent = label; btn.disabled = false; }, 2500);
                    return;
                }
                download(await res.blob(), `saarthi_${slug(this.question)}${filteredOnly ? '_filtered' : ''}.xlsx`);
            } catch (e) {
                console.error('Visual pane export failed:', e);
            } finally {
                if (btn.textContent === 'Preparing…') { btn.textContent = label; btn.disabled = false; }
            }
        }

        exportCsv() {
            const records = this.filtered();
            const columns = (this.bundle.columns || []).filter((c) => c.name !== E().RECORDS && !c.virtual).map((c) => c.name);
            const lines = [columns.map(csvCell).join(',')].concat(records.map((r) => columns.map((c) => csvCell(r.row[c])).join(',')));
            download(new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }),
                `saarthi_${slug(this.question)}${this.store.hasFilters() ? '_filtered' : ''}.csv`);
        }
    }

    // =====================================================================
    /** One rendering of the pane: the inline card or the Explore panel. */
    class Surface {
        constructor(pane, host, mode, trigger) {
            this.pane = pane;
            this.mode = mode;
            this.trigger = trigger || null;
            this.chart = null;
            this.resizeObserver = null;
            this.tableUi = { page: 0, sort: null };
            this.search = {};
            if (mode === 'explore') {
                this.overlay = document.createElement('div');
                this.overlay.className = 'sv-explore';
                this.overlay.setAttribute('role', 'dialog');
                this.overlay.setAttribute('aria-modal', 'true');
                this.overlay.setAttribute('aria-label', 'Explore results');
                this.overlay.addEventListener('mousedown', (e) => { if (e.target === this.overlay) this.close(); });
                this.onKey = (e) => { if (e.key === 'Escape') this.close(); };
                document.addEventListener('keydown', this.onKey);
                document.body.appendChild(this.overlay);
                document.body.classList.add('sv-no-scroll');
                this.host = this.overlay;
            } else {
                this.host = host;
            }
        }

        dispose() {
            if (this.resizeObserver) { this.resizeObserver.disconnect(); this.resizeObserver = null; }
            if (this.chart) { this.chart.dispose(); this.chart = null; }
        }

        close() {
            if (this.mode !== 'explore') return;
            this.dispose();
            document.removeEventListener('keydown', this.onKey);
            this.overlay.remove();
            document.body.classList.remove('sv-no-scroll');
            this.pane.explore = null;
            if (this.trigger && this.trigger.isConnected) this.trigger.focus();
        }

        render() {
            const pane = this.pane;
            const { bundle, store } = pane;
            const s = store.state;
            const view = pane.viewsById[s.view] || bundle.views[0];
            const measure = view.measure_mode === 'fixed' ? (view.y_measure || s.measure) : s.measure;
            const mcol = pane.measureCol(measure);
            const records = pane.filtered();
            const units = F().getUnits();
            const topN = s.topN || null;

            const ctx = {
                view, records, prep: pane.prep, bundle, cols: pane.prep.cols, store,
                measure, measureCol: mcol, units, topN,
                maxSeries: bundle.max_series || 8, colorFor: pane.colorFor,
                totalRows: pane.prep.records.length,
            };

            let built = null;
            if (view.kind !== 'data' && records.length && typeof window.echarts !== 'undefined') {
                try { built = SV.charts.build(ctx); } catch (e) { console.error('Visual pane chart failed:', e); }
            }
            const meta = (built && built.meta) || {};
            const topText = meta.cut && meta.shown < meta.total ? `Top ${meta.shown} ` : '';
            const sideScroll = this.mode === 'explore' && this.host.querySelector('.sv-side')
                ? this.host.querySelector('.sv-side').scrollTop : 0;

            this.dispose();
            this.host.innerHTML = this.mode === 'explore'
                ? this.exploreHtml(view, mcol, records, topText, built, meta)
                : this.cardHtml(view, mcol, records, topText, built, meta);
            if (this.mode === 'explore') {
                const side = this.host.querySelector('.sv-side');
                if (side) side.scrollTop = sideScroll;
            }
            this.bind(view);

            const body = this.host.querySelector('.sv-body');
            if (view.kind === 'data') {
                SV.table.renderData(body, ctx, this.tableUi);
            } else if (built) {
                const holder = body.querySelector('.sv-chart');
                const h = this.mode === 'explore' ? Math.max(420, Math.round(built.height * 1.25)) : Math.min(Math.max(built.height, 240), 460);
                holder.style.height = `${h}px`;
                this.chart = window.echarts.init(holder, null, { renderer: 'canvas' });
                this.chart.setOption(built.option);
                this.chart.on('click', (p) => {
                    const ev = p.event && p.event.event;
                    pane.applyClick(built.click ? built.click(p) : [], !!(ev && (ev.ctrlKey || ev.metaKey)));
                });
                if (typeof ResizeObserver !== 'undefined') {
                    this.resizeObserver = new ResizeObserver(() => { if (this.chart) this.chart.resize(); });
                    this.resizeObserver.observe(holder);
                }
            }
            if (this.mode === 'explore' && !this.focusedOnce) {
                this.focusedOnce = true;
                const closeBtn = this.host.querySelector('[data-sv-close]');
                if (closeBtn) closeBtn.focus();
            }
        }

        // ---------------- markup ----------------
        tabsHtml(view) {
            return `<div class="sv-tabs" role="tablist" aria-label="Views">${this.pane.bundle.views.map((v) => {
                const on = v.id === view.id;
                return `<button type="button" role="tab" class="sv-tab${on ? ' is-active' : ''}" aria-selected="${on}" tabindex="${on ? 0 : -1}" data-sv-view="${esc(v.id)}" title="${esc(fill(v.question, this.measureLabelFor(v), ''))}">${esc(v.tab)}</button>`;
            }).join('')}</div>`;
        }

        measureLabelFor(v) {
            const s = this.pane.store.state;
            return this.pane.measureCol(v.measure_mode === 'fixed' ? (v.y_measure || s.measure) : s.measure).label;
        }

        measureToggleHtml(view) {
            const measures = this.pane.bundle.measures || [];
            if (measures.length < 2 || view.measure_mode === 'fixed') return '';
            const cur = this.pane.store.state.measure;
            return `<div class="sv-seg" role="group" aria-label="Measure">${measures.map((m) => {
                const on = m === cur;
                return `<button type="button" data-sv-measure="${esc(m)}" class="${on ? 'is-on' : ''}" aria-pressed="${on}">${esc(this.pane.measureCol(m).label)}</button>`;
            }).join('')}</div>`;
        }

        chipsHtml() {
            const chips = this.pane.store.chips(this.pane.bundle);
            if (!chips.length) return '';
            return `<div class="sv-chips" aria-label="Active filters">${chips.map((c) =>
                `<span class="sv-chip"><span class="sv-chip-k">${esc(c.label)}:</span> ${esc(c.text)}<button type="button" data-sv-clear="${esc(c.column)}" aria-label="Remove ${esc(c.label)} filter">×</button></span>`).join('')}
                <button type="button" class="sv-link" data-sv-clear-all>Clear all</button></div>`;
        }

        notesHtml(meta) {
            const notes = (this.pane.bundle.notes || []).concat(meta.notes || []);
            if (!notes.length) return '';
            return `<div class="sv-notes">${notes.map((n) => `<div class="sv-note" role="note"><span aria-hidden="true">⚠</span> ${esc(n)}</div>`).join('')}</div>`;
        }

        topNHtml(meta) {
            if (!meta.cut) return '';
            const cur = this.pane.store.state.topN || 0;
            const opts = TOP_N_CHOICES.map((n) => `<option value="${n}" ${n === cur ? 'selected' : ''}>${n ? `Top ${n}` : 'All'}</option>`).join('');
            const of = meta.shown < meta.total ? `Showing ${meta.shown} of ${meta.total}` : `All ${meta.total} shown`;
            return `<div class="sv-foot"><span>${esc(of)}</span><label class="sv-inline-label">Show <select data-sv-topn>${opts}</select></label></div>`;
        }

        bodyHtml(view, records, built) {
            if (view.kind === 'data') return '<div class="sv-body"></div>';
            if (typeof window.echarts === 'undefined') {
                return '<div class="sv-body"><div class="sv-empty">Charts could not load (no connection to the chart library). The Data table tab still works.</div></div>';
            }
            if (!records.length || !built) {
                return `<div class="sv-body"><div class="sv-empty">No data for the current filters.${this.pane.store.hasFilters() ? ' <button type="button" class="sv-link" data-sv-clear-all>Clear filters</button>' : ''}</div></div>`;
            }
            return '<div class="sv-body"><div class="sv-chart" role="img" aria-label="' + esc(view.tab) + ' chart"></div></div>';
        }

        headingHtml(view, mcol, topText) {
            return `<div class="sv-heading">
                <div class="sv-title">${esc(fill(view.title, mcol.label, topText))}</div>
                <div class="sv-question">${esc(fill(view.question, mcol.label, topText))}</div>
            </div>`;
        }

        cardHtml(view, mcol, records, topText, built, meta) {
            return `
                <div class="sv-head">
                    ${this.tabsHtml(view)}
                    <div class="sv-head-tools">
                        ${this.measureToggleHtml(view)}
                        <button type="button" class="sv-btn sv-btn-primary" data-sv-explore title="Open filters, totals and exports">Explore ⤢</button>
                    </div>
                </div>
                ${this.chipsHtml()}
                ${this.notesHtml(meta)}
                ${this.headingHtml(view, mcol, topText)}
                ${this.bodyHtml(view, records, built)}
                ${this.topNHtml(meta)}`;
        }

        exploreHtml(view, mcol, records, topText, built, meta) {
            const units = F().getUnits();
            const pane = this.pane;
            return `
                <div class="sv-explore-panel">
                    <div class="sv-explore-head">
                        <div class="sv-explore-title">
                            <div class="sv-kicker">Explore</div>
                            <div class="sv-explore-q">${esc(pane.question || 'Results')}</div>
                        </div>
                        <div class="sv-head-tools">
                            <label class="sv-inline-label">Numbers
                                <select data-sv-units>
                                    <option value="indian" ${units === 'indian' ? 'selected' : ''}>Lakh / Crore</option>
                                    <option value="intl" ${units === 'intl' ? 'selected' : ''}>K / M / B</option>
                                </select>
                            </label>
                            <button type="button" class="sv-btn" data-sv-excel>⬇ Excel${pane.store.hasFilters() ? ' (filtered)' : ''}</button>
                            <button type="button" class="sv-btn" data-sv-csv>CSV</button>
                            <button type="button" class="sv-btn" data-sv-png ${view.kind === 'data' || !built ? 'disabled' : ''}>PNG</button>
                            <button type="button" class="sv-btn sv-close" data-sv-close aria-label="Close Explore">✕</button>
                        </div>
                    </div>
                    ${this.kpisHtml(records)}
                    <div class="sv-explore-body">
                        <aside class="sv-side" aria-label="Filters">${this.slicersHtml()}</aside>
                        <section class="sv-main">
                            <div class="sv-head">${this.tabsHtml(view)}<div class="sv-head-tools">${this.measureToggleHtml(view)}</div></div>
                            ${this.chipsHtml()}
                            ${this.notesHtml(meta)}
                            ${this.headingHtml(view, mcol, topText)}
                            ${this.bodyHtml(view, records, built)}
                            ${this.topNHtml(meta)}
                        </section>
                    </div>
                </div>`;
        }

        kpisHtml(records) {
            const pane = this.pane;
            const all = pane.prep.records;
            const filtered = pane.store.hasFilters();
            const units = F().getUnits();
            const measures = (pane.bundle.measures || []).slice(0, MAX_KPIS);
            const cards = measures.map((m) => {
                const col = pane.measureCol(m);
                const v = E().total(records, m, col.aggregation);
                const whole = E().total(all, m, col.aggregation);
                const aggWord = col.aggregation === 'avg' ? 'Average ' : col.aggregation === 'min' ? 'Lowest ' : col.aggregation === 'max' ? 'Highest ' : '';
                let sub = '';
                if (filtered && whole && col.aggregation !== 'avg' && col.aggregation !== 'min' && col.aggregation !== 'max') {
                    sub = `${Math.round((v / whole) * 1000) / 10}% of ${F().formatValue(whole, col, { compact: true, units })}`;
                } else if (filtered) {
                    sub = `All rows: ${F().formatValue(whole, col, { compact: true, units })}`;
                }
                return `<div class="sv-kpi"><div class="sv-kpi-label">${esc(aggWord + col.label)}</div>
                    <div class="sv-kpi-value" title="${esc(F().formatValue(v, col, { units }))}">${esc(F().formatValue(v, col, { compact: true, units }))}</div>
                    ${sub ? `<div class="sv-kpi-sub">${esc(sub)}</div>` : ''}</div>`;
            }).join('');
            const rowsCard = `<div class="sv-kpi"><div class="sv-kpi-label">Rows</div><div class="sv-kpi-value">${records.length.toLocaleString()}</div>
                ${filtered ? `<div class="sv-kpi-sub">of ${all.length.toLocaleString()}</div>` : ''}</div>`;
            return `<div class="sv-kpis">${cards}${rowsCard}</div>`;
        }

        slicersHtml() {
            const pane = this.pane;
            const { bundle, store, prep } = pane;
            const s = store.state;
            const units = F().getUnits();
            const parts = [];
            (bundle.filters || []).forEach((f) => {
                if (f.type === 'period_range') {
                    const opts = (sel, placeholder) => `<option value="">${placeholder}</option>` + prep.periods.map((p) =>
                        `<option value="${esc(p)}" ${p === sel ? 'selected' : ''}>${esc(F().periodLabel(p, prep.bucket))}</option>`).join('');
                    parts.push(`<div class="sv-slicer">
                        <div class="sv-slicer-head"><span>${esc(f.label)}</span>${s.period.from || s.period.to ? '<button type="button" class="sv-link" data-sv-clear="__period__">Clear</button>' : ''}</div>
                        <div class="sv-period">
                            <label>From <select data-sv-period="from">${opts(s.period.from, 'Earliest')}</select></label>
                            <label>To <select data-sv-period="to">${opts(s.period.to, 'Latest')}</select></label>
                        </div></div>`);
                    return;
                }
                const col = f.column;
                const selected = s.values[col] || new Set();
                const measure = s.measure;
                const mcol = pane.measureCol(measure);
                const reachable = E().ranked(pane.filtered(col), col, measure, mcol.aggregation, null).items;
                const reachableKeys = new Set(reachable.map((g) => g.key));
                const items = reachable.map((g) => ({ key: g.key, value: g.value }))
                    .concat(Array.from(selected).filter((k) => !reachableKeys.has(k)).map((k) => ({ key: k, value: null })));
                const q = (this.search[col] || '').toLowerCase();
                const matching = q ? items.filter((it) => String(it.key).toLowerCase().includes(q)) : items;
                const shown = matching.slice(0, SLICER_LIMIT);
                const list = shown.map((it) => {
                    const on = selected.has(it.key);
                    return `<label class="sv-check${on ? ' is-on' : ''}">
                        <input type="checkbox" data-sv-value="${esc(it.key)}" data-sv-col="${esc(col)}" ${on ? 'checked' : ''}>
                        <span class="sv-check-name" title="${esc(it.key)}">${esc(it.key)}</span>
                        <span class="sv-check-val">${it.value === null ? '' : esc(F().formatValue(it.value, mcol, { compact: true, units }))}</span>
                    </label>`;
                }).join('');
                const more = matching.length > shown.length ? `<div class="sv-slicer-more">${matching.length - shown.length} more - type to search</div>` : '';
                parts.push(`<div class="sv-slicer">
                    <div class="sv-slicer-head"><span>${esc(f.label)}${selected.size ? ` <span class="sv-count">${selected.size}</span>` : ''}</span>
                        ${selected.size ? `<button type="button" class="sv-link" data-sv-clear="${esc(col)}">Clear</button>` : ''}</div>
                    ${f.searchable || items.length > 12 ? `<input type="search" class="sv-search" placeholder="Search ${esc(f.label)}…" data-sv-search="${esc(col)}" value="${esc(this.search[col] || '')}" aria-label="Search ${esc(f.label)}">` : ''}
                    <div class="sv-check-list" data-sv-list="${esc(col)}">${list || '<div class="sv-slicer-more">No values</div>'}</div>${more}
                </div>`);
            });
            return parts.join('') || '<div class="sv-empty">Nothing to filter by.</div>';
        }

        // ---------------- events ----------------
        bind(view) {
            const pane = this.pane;
            const store = pane.store;
            const host = this.host;
            const on = (sel, ev, fn) => host.querySelectorAll(sel).forEach((el) => el.addEventListener(ev, fn));

            on('[data-sv-view]', 'click', (e) => {
                this.tableUi.page = 0;
                store.set({ view: e.currentTarget.dataset.svView }, 'view');
                const again = host.querySelector(`[data-sv-view="${CSS.escape(store.state.view)}"]`);
                if (again) again.focus();
            });
            on('[role="tab"]', 'keydown', (e) => {
                if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
                const ids = pane.bundle.views.map((v) => v.id);
                const i = ids.indexOf(store.state.view);
                const next = ids[(i + (e.key === 'ArrowRight' ? 1 : ids.length - 1)) % ids.length];
                store.set({ view: next }, 'view');
                const el = host.querySelector(`[data-sv-view="${CSS.escape(next)}"]`);
                if (el) el.focus();
                e.preventDefault();
            });
            on('[data-sv-measure]', 'click', (e) => store.set({ measure: e.currentTarget.dataset.svMeasure }, 'measure'));
            on('[data-sv-topn]', 'change', (e) => store.set({ topN: Number(e.currentTarget.value) }, 'topN'));
            on('[data-sv-clear]', 'click', (e) => store.clear(e.currentTarget.dataset.svClear));
            on('[data-sv-clear-all]', 'click', () => store.clear());
            on('[data-sv-explore]', 'click', (e) => pane.openExplore(e.currentTarget));
            on('[data-sv-close]', 'click', () => this.close());
            on('[data-sv-excel]', 'click', (e) => pane.exportExcel(e.currentTarget));
            on('[data-sv-csv]', 'click', () => pane.exportCsv());
            on('[data-sv-png]', 'click', () => {
                if (!this.chart) return;
                const url = this.chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: SV.charts.THEME.surface });
                fetch(url).then((r) => r.blob()).then((b) => download(b, `saarthi_${slug(view.tab)}.png`));
            });
            on('[data-sv-units]', 'change', (e) => {
                F().setUnits(e.currentTarget.value);
                window.dispatchEvent(new Event(UNITS_EVENT));
            });
            on('[data-sv-period]', 'change', () => {
                const from = host.querySelector('[data-sv-period="from"]').value;
                const to = host.querySelector('[data-sv-period="to"]').value;
                store.setPeriod(from, to);
            });
            on('input[data-sv-value]', 'change', (e) => {
                const col = e.currentTarget.dataset.svCol;
                const next = new Set(store.state.values[col] || []);
                if (e.currentTarget.checked) next.add(e.currentTarget.dataset.svValue);
                else next.delete(e.currentTarget.dataset.svValue);
                store.setValues(col, next);
            });
            on('[data-sv-search]', 'input', (e) => {
                const col = e.currentTarget.dataset.svSearch;
                this.search[col] = e.currentTarget.value;
                const list = host.querySelector(`[data-sv-list="${CSS.escape(col)}"]`);
                if (!list) return;
                const q = this.search[col].toLowerCase();
                list.querySelectorAll('.sv-check').forEach((row) => {
                    const name = row.querySelector('.sv-check-name').textContent.toLowerCase();
                    row.style.display = !q || name.includes(q) ? '' : 'none';
                });
            });
            // Values past the first SLICER_LIMIT aren't in the list yet -
            // Enter re-renders it from the full set.
            on('[data-sv-search]', 'keydown', (e) => {
                if (e.key !== 'Enter') return;
                e.preventDefault();
                const col = e.currentTarget.dataset.svSearch;
                this.render();
                const box = this.host.querySelector(`[data-sv-search="${CSS.escape(col)}"]`);
                if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
            });
        }
    }

    // =====================================================================
    function readPayload(root) {
        let bundle = null, rows = null;
        try { bundle = JSON.parse(root.getAttribute(ATTR_BUNDLE) || 'null'); } catch (e) { bundle = null; }
        try { rows = root.hasAttribute(ATTR_ROWS) ? JSON.parse(root.getAttribute(ATTR_ROWS)) : null; } catch (e) { rows = null; }
        return {
            bundle, rows,
            exportId: root.getAttribute(ATTR_EXPORT) || null,
            question: root.getAttribute(ATTR_QUESTION) || '',
        };
    }

    function start(root, payload) {
        if (root._svPane) root._svPane.destroy();
        root.classList.add('sv-pane');
        root._svPane = new Pane(root, payload);
        return root._svPane;
    }

    function unavailable(root, text) {
        root.innerHTML = `<div class="sv-empty">${esc(text)}</div>`;
    }

    /**
     * Mount the pane for one answer.
     *   container: element to render into (its content is replaced)
     *   payload:   {bundle, rows, exportId, question}
     * Bundle/rows are stored on the element first, synchronously, so a chat
     * save made right after this call already includes them.
     */
    function mount(container, payload) {
        if (!container || !payload || !payload.bundle || !Array.isArray(payload.rows)) return null;
        container.setAttribute(ATTR_BUNDLE, JSON.stringify(payload.bundle));
        const rowsJson = JSON.stringify(payload.rows);
        if (rowsJson.length <= MAX_EMBEDDED_ROWS_CHARS || !payload.exportId) container.setAttribute(ATTR_ROWS, rowsJson);
        if (payload.exportId) container.setAttribute(ATTR_EXPORT, payload.exportId);
        if (payload.question) container.setAttribute(ATTR_QUESTION, payload.question);
        container.classList.add('sv-pane');
        return start(container, payload);
    }

    /** Redraw every saved pane inside `container` after a chat is restored. */
    function rehydrate(container) {
        const scope = container || document;
        scope.querySelectorAll(`[${ATTR_BUNDLE}]`).forEach((root) => {
            const payload = readPayload(root);
            if (!payload.bundle) { unavailable(root, 'Visuals unavailable for this older answer - re-run the question to see them.'); return; }
            if (payload.rows) { start(root, payload); return; }
            if (!payload.exportId || typeof window.authFetch !== 'function') {
                unavailable(root, 'Visuals unavailable for this older answer - re-run the question to see them.');
                return;
            }
            unavailable(root, 'Loading visuals…');
            window.authFetch(`/api/export/results/${encodeURIComponent(payload.exportId)}/rows`)
                .then((res) => (res.ok ? res.json() : null))
                .then((data) => {
                    if (!data || !Array.isArray(data.rows)) {
                        unavailable(root, 'The data behind these visuals has expired - re-run the question to see them.');
                        return;
                    }
                    start(root, Object.assign(payload, { rows: data.rows }));
                })
                .catch(() => unavailable(root, 'Could not load the visuals - re-run the question to see them.'));
        });
    }

    SV.mount = mount;
    SV.rehydrate = rehydrate;
    SV.Pane = Pane;
})();
