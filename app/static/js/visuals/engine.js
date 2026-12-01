/**
 * Saarthi visual pane - data engine. Prepares the answer's rows once, then
 * filters and aggregates them in the browser for every view, so slicers and
 * chart clicks never need a new query.
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});
    const F = () => SV.format;

    const BLANK = '(blank)';
    const OTHERS = 'Others';
    const RECORDS = '__records__';

    function dimValue(v) {
        if (v === null || v === undefined || (typeof v === 'string' && !v.trim())) return BLANK;
        return String(v);
    }

    /**
     * rows -> { records, cols, periods, timeCol, bucket }
     * Each record: { i, row, t (period key|null), d: {dim: value}, m: {measure: number|null} }
     */
    function prepare(rows, bundle) {
        const cols = {};
        (bundle.columns || []).forEach((c) => { cols[c.name] = c; });
        const timeCol = bundle.time ? cols[bundle.time] : null;
        const bucket = timeCol ? (timeCol.bucket || timeCol.grain || 'day') : null;
        const dims = bundle.dimensions || [];
        const measures = (bundle.measures || []).filter((m) => m !== RECORDS);
        const periodSet = new Set();

        const records = (rows || []).map((row, i) => {
            const rec = { i, row, t: null, d: {}, m: {} };
            if (timeCol) {
                rec.t = timeCol.parts
                    ? F().compositeKey(row, timeCol.parts)
                    : F().periodKey(F().parseTime(row[timeCol.name], timeCol.grain === 'year'), bucket);
                if (rec.t) periodSet.add(rec.t);
            }
            dims.forEach((d) => { rec.d[d] = dimValue(row[d]); });
            measures.forEach((m) => { rec.m[m] = F().toNumber(row[m]); });
            return rec;
        });
        return { records, cols, timeCol, bucket, periods: Array.from(periodSet).sort() };
    }

    /** Records passing the filters. `except` skips one column's own filter
     *  (a slicer lists the values still reachable under the *other* filters). */
    function applyFilters(records, filters, except) {
        const values = filters.values || {};
        const active = Object.keys(values).filter((c) => c !== except && values[c] && values[c].size);
        const period = filters.period || {};
        const usePeriod = except !== '__period__' && (period.from || period.to);
        return records.filter((r) => {
            if (usePeriod) {
                if (r.t === null) return false;
                if (period.from && r.t < period.from) return false;
                if (period.to && r.t > period.to) return false;
            }
            for (const c of active) {
                if (!values[c].has(r.d[c])) return false;
            }
            return true;
        });
    }

    function newAcc() { return { sum: 0, n: 0, rows: 0, min: Infinity, max: -Infinity }; }
    function addTo(acc, v) {
        acc.rows += 1;
        if (v === null || v === undefined) return;
        acc.sum += v; acc.n += 1;
        if (v < acc.min) acc.min = v;
        if (v > acc.max) acc.max = v;
    }
    function finish(acc, aggregation) {
        switch (aggregation) {
            case 'count': return acc.rows;
            case 'avg': return acc.n ? acc.sum / acc.n : null;
            case 'min': return acc.n ? acc.min : null;
            case 'max': return acc.n ? acc.max : null;
            default: return acc.n ? acc.sum : null;
        }
    }
    function merge(a, b) {
        return { sum: a.sum + b.sum, n: a.n + b.n, rows: a.rows + b.rows, min: Math.min(a.min, b.min), max: Math.max(a.max, b.max) };
    }

    function keyOf(rec, field) { return field === '__time__' ? rec.t : rec.d[field]; }

    /**
     * Group records by `fields` (dimension names, or '__time__' for the
     * period) and aggregate one measure. Returns Map(joinedKey -> {keys, acc}).
     */
    function group(records, fields, measure) {
        const out = new Map();
        records.forEach((r) => {
            const keys = fields.map((f) => keyOf(r, f));
            if (keys.some((k) => k === null || k === undefined)) return;
            const id = keys.join('\u0001');
            let g = out.get(id);
            if (!g) { g = { keys, acc: newAcc() }; out.set(id, g); }
            addTo(g.acc, measure === RECORDS ? 1 : r.m[measure]);
        });
        return out;
    }

    function total(records, measure, aggregation) {
        const acc = newAcc();
        records.forEach((r) => addTo(acc, measure === RECORDS ? 1 : r.m[measure]));
        return finish(acc, aggregation);
    }

    /**
     * Values of one field ranked by the measure (desc), cut to topN with the
     * rest folded into "Others" (folded with the right aggregation - an
     * average of the remaining rows, not a sum of averages).
     */
    function ranked(records, field, measure, aggregation, topN) {
        const groups = Array.from(group(records, [field], measure).values())
            .map((g) => ({ key: g.keys[0], acc: g.acc, value: finish(g.acc, aggregation) }))
            .filter((g) => g.value !== null)
            .sort((a, b) => (b.value - a.value) || String(a.key).localeCompare(String(b.key)));
        if (!topN || groups.length <= topN) return { items: groups, others: null, total: groups.length };
        const kept = groups.slice(0, topN);
        let acc = newAcc();
        groups.slice(topN).forEach((g) => { acc = merge(acc, g.acc); });
        return {
            items: kept,
            others: { key: OTHERS, acc, value: finish(acc, aggregation), count: groups.length - topN },
            total: groups.length,
        };
    }

    SV.engine = { prepare, applyFilters, group, total, ranked, finish, newAcc, merge, add: addTo, BLANK, OTHERS, RECORDS };
})();
