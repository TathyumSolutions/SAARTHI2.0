/**
 * Saarthi theme (Dark / Light / System).
 *
 * Loaded synchronously in <head> so the saved theme is applied to <html>
 * before the first paint (no flash of the wrong theme). The choice is kept
 * per browser in localStorage; "system" follows the OS colour-scheme and
 * updates live when the OS setting changes.
 *
 * API (window.SaarthiTheme):
 *   getPreference()  -> 'dark' | 'light' | 'system'
 *   setPreference(p) -> saves and applies p
 *   current()        -> the applied theme, 'dark' | 'light'
 * Every change fires a 'saarthi:themechange' event on window with
 * detail { theme, preference }.
 */
(function () {
    'use strict';

    const STORAGE_KEY = 'saarthi.theme';
    const PREFERENCES = ['dark', 'light', 'system'];
    const DEFAULT_PREFERENCE = 'dark';
    const osQuery = window.matchMedia('(prefers-color-scheme: light)');

    function readPreference() {
        try {
            const saved = localStorage.getItem(STORAGE_KEY);
            return PREFERENCES.includes(saved) ? saved : DEFAULT_PREFERENCE;
        } catch {
            return DEFAULT_PREFERENCE; // storage blocked (privacy mode)
        }
    }

    function resolve(preference) {
        if (preference === 'system') return osQuery.matches ? 'light' : 'dark';
        return preference;
    }

    function apply(preference) {
        const theme = resolve(preference);
        const root = document.documentElement;
        root.dataset.theme = theme;
        root.style.colorScheme = theme; // native form controls and scrollbars
        window.dispatchEvent(new CustomEvent('saarthi:themechange', { detail: { theme, preference } }));
        return theme;
    }

    function setPreference(preference) {
        if (!PREFERENCES.includes(preference)) return;
        try {
            localStorage.setItem(STORAGE_KEY, preference);
        } catch {
            /* not persisted; still applied for this page */
        }
        apply(preference);
    }

    osQuery.addEventListener('change', () => {
        if (readPreference() === 'system') apply('system');
    });

    // Keep other open tabs in step with a change made in this one.
    window.addEventListener('storage', (event) => {
        if (event.key === STORAGE_KEY) apply(readPreference());
    });

    window.SaarthiTheme = {
        getPreference: readPreference,
        setPreference,
        current: () => document.documentElement.dataset.theme || 'dark',
    };

    apply(readPreference());
})();
