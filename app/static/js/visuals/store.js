/**
 * Saarthi visual pane - filter store. One store per answer, shared by the
 * inline card and the Explore panel, so a filter set in either shows in both.
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});

    class Store {
        constructor(bundle) {
            this.state = {
                values: {},                    // column -> Set of selected values
                period: { from: null, to: null },
                measure: bundle.default_measure,
                topN: bundle.top_n || 5,
                view: bundle.default_view || (bundle.views[0] || {}).id,
                pivot: null,                   // {rows: [...], cols: col|null} chosen in the Data tab
                tableMode: 'grid',
            };
            this.listeners = new Set();
        }

        subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }

        emit(what) { this.listeners.forEach((fn) => { try { fn(what); } catch (e) { console.error(e); } }); }

        set(patch, what) {
            Object.assign(this.state, patch);
            this.emit(what || Object.keys(patch)[0]);
        }

        setValues(column, values) {
            const next = Object.assign({}, this.state.values);
            if (!values || !values.size) delete next[column]; else next[column] = new Set(values);
            this.set({ values: next }, 'filters');
        }

        /** Chart click: focus on one value; clicking it again clears.
         *  With `additive` (Ctrl/Cmd-click) the value is added/removed. */
        toggleValue(column, value, additive) {
            const current = this.state.values[column] || new Set();
            let next;
            if (additive) {
                next = new Set(current);
                if (next.has(value)) next.delete(value); else next.add(value);
            } else {
                next = current.size === 1 && current.has(value) ? new Set() : new Set([value]);
            }
            this.setValues(column, next);
        }

        setPeriod(from, to) {
            if (from && to && from > to) [from, to] = [to, from];
            this.set({ period: { from: from || null, to: to || null } }, 'filters');
        }

        clear(column) {
            if (column === '__period__') return this.setPeriod(null, null);
            if (column) return this.setValues(column, null);
            this.state.values = {};
            this.state.period = { from: null, to: null };
            this.emit('filters');
        }

        hasFilters() {
            return Object.keys(this.state.values).length > 0 || !!(this.state.period.from || this.state.period.to);
        }

        /** Active filters as [{column, label, text}] for chips and exports. */
        chips(bundle) {
            const F = SV.format;
            const cols = {};
            (bundle.columns || []).forEach((c) => { cols[c.name] = c; });
            const out = [];
            const p = this.state.period;
            if ((p.from || p.to) && bundle.time) {
                const col = cols[bundle.time] || {};
                const grain = col.bucket || col.grain;
                const from = p.from ? F.periodLabel(p.from, grain) : 'start';
                const to = p.to ? F.periodLabel(p.to, grain) : 'latest';
                out.push({ column: '__period__', label: col.label || 'Period', text: from === to ? from : `${from} – ${to}` });
            }
            Object.keys(this.state.values).forEach((c) => {
                const vals = Array.from(this.state.values[c]);
                const text = vals.length <= 2 ? vals.join(', ') : `${vals.slice(0, 2).join(', ')} +${vals.length - 2}`;
                out.push({ column: c, label: (cols[c] || {}).label || c, text, all: vals });
            });
            return out;
        }

        summary(bundle) {
            return this.chips(bundle).map((c) => `${c.label}: ${c.all ? c.all.join(', ') : c.text}`).join('; ');
        }
    }

    SV.Store = Store;
})();
