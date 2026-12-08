# RapiDoc (vendored)

- Package: `rapidoc` 15.0.0 from npm (https://github.com/rapi-doc/RapiDoc), MIT licensed — see `LICENSE.txt`.
- File: `dist/rapidoc-min.js`, unmodified. `rapidoc-flow-min.js.LICENSE.txt` is the package's notice for the third-party code it bundles.
- Used by the Saarthi Gateway API reference page (`app/templates/gateway_docs.html`).
  Served from here instead of a CDN so the page works offline and loads no third-party script at runtime.

To update: `npm pack rapidoc`, then copy `package/dist/rapidoc-min.js` and the license files here.
