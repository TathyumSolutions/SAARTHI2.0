/**
 * Settings > Appearance: binds the Dark / Light / System radios to
 * window.SaarthiTheme (js/theme.js, loaded in base.html <head>).
 */
(function () {
    'use strict';

    function init() {
        const radios = document.querySelectorAll('input[name="theme"]');
        if (!radios.length || !window.SaarthiTheme) return;

        const sync = () => {
            const preference = window.SaarthiTheme.getPreference();
            radios.forEach((radio) => { radio.checked = radio.value === preference; });
        };

        radios.forEach((radio) => {
            radio.addEventListener('change', () => {
                if (radio.checked) window.SaarthiTheme.setPreference(radio.value);
            });
        });

        // Another tab may change the theme; keep the radios truthful.
        window.addEventListener('saarthi:themechange', sync);
        sync();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
