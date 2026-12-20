/**
 * Saarthi theme (Dark / Light).
 *
 * Loaded synchronously in <head> so the saved theme is applied to <html>
 * before the first paint (no flash of the wrong theme). The choice is kept
 * per browser in localStorage.
 *
 * API (window.SaarthiTheme):
 *   getPreference()  -> 'dark' | 'light'
 *   setPreference(p) -> saves and applies p
 *   current()        -> the applied theme, 'dark' | 'light'
 * Every change fires a 'saarthi:themechange' event on window with
 * detail { theme, preference }.
 */
(function () {
    'use strict';

    const STORAGE_KEY = 'saarthi.theme';
    const PREFERENCES = ['dark', 'light'];
    const DEFAULT_PREFERENCE = 'dark';

    function readPreference() {
        try {
            const saved = localStorage.getItem(STORAGE_KEY);
            if (PREFERENCES.includes(saved)) return saved;
            // The old "System" option is gone: keep what those users were
            // seeing by saving the OS setting once as their fixed choice.
            if (saved === 'system') {
                const migrated = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
                localStorage.setItem(STORAGE_KEY, migrated);
                return migrated;
            }
            return DEFAULT_PREFERENCE;
        } catch {
            return DEFAULT_PREFERENCE; // storage blocked (privacy mode)
        }
    }

    function apply(preference) {
        const theme = preference;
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
