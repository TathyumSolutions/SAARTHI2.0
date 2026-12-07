/**
 * Saarthi visual pane - formatting and time helpers.
 *
 * Period keys must match the backend's
 * (app/services/visual_bundle/time_utils.py): "2026-06", "2026-Q2",
 * "2026-W07", "2026-06-15", "2026" - plain strings that sort in time order.
 */
(function () {
    'use strict';
    const SV = (window.SaarthiVisuals = window.SaarthiVisuals || {});

    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const MONTH_INDEX = MONTHS.reduce((acc, m, i) => { acc[m.toLowerCase()] = i + 1; return acc; }, {});

    const RE_ISO = /^\s*(\d{4})-(\d{1,2})(?:-(\d{1,2}))?(?:[ T].*)?$/;
    const RE_YEAR = /^\s*(\d{4})\s*$/;
    const RE_QUARTER = /^\s*(\d{4})[\s-]*Q([1-4])\s*$/i;
    const RE_QUARTER_REV = /^\s*Q([1-4])[\s-]*(\d{4})\s*$/i;
    const RE_DMY = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})/;
    const RE_MON_YEAR = /^\s*([A-Za-z]{3})[A-Za-z]*[\s,-]+(\d{4})\s*$/;
    const RE_RFC1123 = /^\s*[A-Za-z]{3},\s+(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})/;

    function ymd(y, m, d) {
        const dt = new Date(Date.UTC(y, m - 1, d));
        if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
        return { y, m, d };
    }

    /** A cell as {y, m, d}, or null. */
    function parseTime(value, yearColumn) {
        if (value === null || value === undefined || typeof value === 'boolean') return null;
        if (typeof value === 'number') {
            return yearColumn && Number.isInteger(value) && value >= 1900 && value <= 2200 ? { y: value, m: 1, d: 1 } : null;
        }
        const text = String(value).trim();
        if (!text) return null;
        let m = RE_ISO.exec(text);
        if (m) return ymd(+m[1], +m[2], +(m[3] || 1));
        m = RE_QUARTER.exec(text);
        if (m) return { y: +m[1], m: (+m[2] - 1) * 3 + 1, d: 1 };
        m = RE_QUARTER_REV.exec(text);
        if (m) return { y: +m[2], m: (+m[1] - 1) * 3 + 1, d: 1 };
        m = RE_RFC1123.exec(text);
        if (m && MONTH_INDEX[m[2].toLowerCase()]) return ymd(+m[3], MONTH_INDEX[m[2].toLowerCase()], +m[1]);
        m = RE_MON_YEAR.exec(text);
        if (m && MONTH_INDEX[m[1].toLowerCase()]) return { y: +m[2], m: MONTH_INDEX[m[1].toLowerCase()], d: 1 };
        m = RE_DMY.exec(text);
        if (m) return ymd(+m[3], +m[2], +m[1]);
        m = RE_YEAR.exec(text);
        if (m && yearColumn) return { y: +m[1], m: 1, d: 1 };
        return null;
    }

    function pad(n, w) { return String(n).padStart(w || 2, '0'); }

    function isoWeek(t) {
        const date = new Date(Date.UTC(t.y, t.m - 1, t.d));
        const day = date.getUTCDay() || 7;
        date.setUTCDate(date.getUTCDate() + 4 - day);
        const yearStart = new Date(Date.UTC(date.getUTCFullYear(), 0, 1));
        return { year: date.getUTCFullYear(), week: Math.ceil(((date - yearStart) / 86400000 + 1) / 7) };
    }

    function periodKey(t, grain) {
        if (!t) return null;
        switch (grain) {
            case 'year': return pad(t.y, 4);
            case 'quarter': return `${pad(t.y, 4)}-Q${Math.floor((t.m - 1) / 3) + 1}`;
            case 'month': return `${pad(t.y, 4)}-${pad(t.m)}`;
            case 'week': { const w = isoWeek(t); return `${pad(w.year, 4)}-W${pad(w.week)}`; }
            default: return `${pad(t.y, 4)}-${pad(t.m)}-${pad(t.d)}`;
        }
    }

    function periodLabel(key, grain) {
        if (!key) return '';
        const parts = String(key).split('-');
        switch (grain) {
            case 'month_of_year': return MONTHS[+key - 1] || String(key);
            case 'quarter_of_year': return String(key);
            case 'week_of_year': return `Week ${+String(key).slice(1)}`;
            case 'month': return `${MONTHS[+parts[1] - 1]} ${parts[0]}`;
            case 'quarter': return `${parts[1]} ${parts[0]}`;
            case 'week': return `Week ${+parts[1].slice(1)}, ${parts[0]}`;
            case 'day': return `${+parts[2]} ${MONTHS[+parts[1] - 1]} ${parts[0]}`;
            default: return String(key);
        }
    }

    /** Short axis label: "Jun 26" style for months, else the long label. */
    function periodTick(key, grain, multiYear) {
        if (grain === 'month' && !multiYear) return MONTHS[+String(key).split('-')[1] - 1];
        return periodLabel(key, grain);
    }

    function stepPeriod(key, grain) {
        if (grain === 'month_of_year') return pad(+key + 1);
        if (grain === 'quarter_of_year') return `Q${+String(key).slice(1) + 1}`;
        if (grain === 'week_of_year') return `W${pad(+String(key).slice(1) + 1)}`;
        const p = String(key).split('-');
        if (grain === 'year') return pad(+key + 1, 4);
        if (grain === 'quarter') {
            const idx = +p[0] * 4 + (+p[1].slice(1) - 1) + 1;
            return `${pad(Math.floor(idx / 4), 4)}-Q${(idx % 4) + 1}`;
        }
        if (grain === 'month') {
            const idx = +p[0] * 12 + (+p[1] - 1) + 1;
            return `${pad(Math.floor(idx / 12), 4)}-${pad((idx % 12) + 1)}`;
        }
        if (grain === 'week') {
            // Monday of ISO week, plus 7 days.
            const y = +p[0], w = +p[1].slice(1);
            const jan4 = new Date(Date.UTC(y, 0, 4));
            const monday = new Date(jan4);
            monday.setUTCDate(jan4.getUTCDate() - ((jan4.getUTCDay() || 7) - 1) + (w - 1) * 7 + 7);
            return periodKey({ y: monday.getUTCFullYear(), m: monday.getUTCMonth() + 1, d: monday.getUTCDate() }, 'week');
        }
        const d = new Date(Date.UTC(+p[0], +p[1] - 1, +p[2] + 1));
        return periodKey({ y: d.getUTCFullYear(), m: d.getUTCMonth() + 1, d: d.getUTCDate() }, 'day');
    }

    /** Every period from first to last (inclusive), capped. */
    function periodsBetween(first, last, grain, limit) {
        const out = [first];
        const cap = limit || 400;
        while (out[out.length - 1] < last && out.length < cap) out.push(stepPeriod(out[out.length - 1], grain));
        return out;
    }

    /**
     * Period key from numeric calendar parts (bundle column `parts`), the
     * same keys as period_parts.composite_key on the server:
     * {year, month} -> "2026-06", {year, quarter} -> "2026-Q2",
     * {year, week} -> "2026-W07", {yyyymm} -> "2026-06", {month} -> "06".
     */
    function compositeKey(row, parts) {
        const int = (v) => {
            const n = toNumber(v);
            return n === null || !Number.isInteger(n) ? null : n;
        };
        if (parts.yyyymm) {
            const v = int(row[parts.yyyymm]);
            return v === null ? null : `${pad(Math.floor(v / 100), 4)}-${pad(v % 100)}`;
        }
        const year = parts.year ? int(row[parts.year]) : null;
        if (parts.year && year === null) return null;
        for (const kind of ['month', 'quarter', 'week']) {
            if (!parts[kind]) continue;
            const v = int(row[parts[kind]]);
            if (v === null) return null;
            if (kind === 'month') return year !== null ? `${pad(year, 4)}-${pad(v)}` : pad(v);
            if (kind === 'quarter') return year !== null ? `${pad(year, 4)}-Q${v}` : `Q${v}`;
            return year !== null ? `${pad(year, 4)}-W${pad(v)}` : `W${pad(v)}`;
        }
        return null;
    }

    const RE_NUMERIC_TEXT = /^\s*-?[\d,]*\.?\d+\s*$/;
    function toNumber(v) {
        if (typeof v === 'number') return Number.isFinite(v) ? v : null;
        if (typeof v === 'string' && RE_NUMERIC_TEXT.test(v)) {
            const n = Number(v.replace(/,/g, ''));
            return Number.isFinite(n) ? n : null;
        }
        return null;
    }

    // ---------- number formatting ----------
    const UNITS_KEY = 'saarthi_number_units';

    function getUnits() {
        try { return localStorage.getItem(UNITS_KEY) === 'intl' ? 'intl' : 'indian'; } catch (e) { return 'indian'; }
    }
    function setUnits(u) {
        try { localStorage.setItem(UNITS_KEY, u === 'intl' ? 'intl' : 'indian'); } catch (e) { /* private mode */ }
    }

    function trimZeros(text) { return text.replace(/\.0+$|(\.\d*?)0+$/, '$1'); }

    function compact(n, units) {
        const abs = Math.abs(n);
        const sign = n < 0 ? '-' : '';
        const steps = units === 'intl'
            ? [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']]
            : [[1e7, ' Cr'], [1e5, ' L'], [1e3, 'K']];
        for (const [size, suffix] of steps) {
            if (abs >= size) {
                const v = abs / size;
                return sign + trimZeros(v.toFixed(v >= 100 ? 0 : v >= 10 ? 1 : 2)) + suffix;
            }
        }
        return sign + trimZeros(abs.toFixed(abs >= 100 ? 0 : 2));
    }

    function grouping(units) { return units === 'intl' ? 'en-US' : 'en-IN'; }

    /**
     * Format a measure value for display.
     *  col: a bundle column profile ({format, percent_scale, integer})
     *  opts.compact: short form for axes/labels; full form for tooltips/tables
     */
    function formatValue(value, col, opts) {
        if (value === null || value === undefined || Number.isNaN(value)) return '–';
        const o = opts || {};
        const units = o.units || getUnits();
        const fmt = (col && col.format) || 'number';
        if (fmt === 'percent') {
            const pct = col && col.percent_scale === 1 ? value * 100 : value;
            return trimZeros(pct.toFixed(Math.abs(pct) >= 10 ? 1 : 2)) + '%';
        }
        if (o.compact && Math.abs(value) >= 1000) return compact(value, units);
        const whole = fmt === 'count' || (col && col.integer && col.aggregation !== 'avg');
        return new Intl.NumberFormat(grouping(units), {
            maximumFractionDigits: whole ? 0 : 2,
        }).format(value);
    }

    function formatCell(value, col, units) {
        if (value === null || value === undefined || value === '') return '';
        if (col && col.role === 'measure') {
            const n = toNumber(value);
            return n === null ? String(value) : formatValue(n, col, { units });
        }
        if (col && col.role === 'time_part') return String(value);
        if (col && col.role === 'time') {
            const t = parseTime(value, col.grain === 'year');
            return t ? periodLabel(periodKey(t, col.grain === 'day' ? 'day' : col.grain), col.grain) : String(value);
        }
        return String(value);
    }

    function esc(text) {
        return String(text === null || text === undefined ? '' : text)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    SV.format = {
        parseTime, periodKey, periodLabel, periodTick, stepPeriod, periodsBetween, compositeKey,
        toNumber, formatValue, formatCell, compact, getUnits, setUnits, esc,
    };
})();
