## Vitessce build patches

The frontend renders Vitessce from the `vitessce` package. Custom views, such as
the Group Builder, are added as plugins. Changes to Vitessce's own views (bug
fixes and behaviour that plugins cannot reach) are made by patches applied when
the frontend is built.

### How patches work

Each patch in [patches.js](../../frontend/patches/patches.js) replaces one exact
snippet of Vitessce's distributed code with a changed version, as Vite reads it.
[plugin.js](../../frontend/patches/plugin.js) applies them in two places:

- in `vite build`, through a Vite plugin;
- in the dev server (`npm run dev`, `just clxpt-dev`), through an esbuild
  plugin, because Vite pre-bundles dependencies with esbuild and its own plugins
  do not run there. The dev server re-bundles dependencies whenever the patch
  list changes. This relies on Vite 7's `optimizeDeps.esbuildOptions`: when
  upgrading Vite, check that the dev server still applies the patches (a missing
  patch only makes the production build fail).

The `vitessce` package is minified, so snippets hold short names (for example
`Ua` or `Ha`) that change with each Vitessce release. Each entry in the patch
list below therefore gives a readable string to search for, which leads back to
the code after an upgrade.

The build stops with an error when a snippet matches more than once
(`Vitessce patch '<name>' matches more than once`) or matches nowhere
(`Vitessce patches not applied: <names>`), so an upgrade cannot silently drop a
patch.

### Upgrading Vitessce

1. Update the exact version of `vitessce` in
   [package.json](../../frontend/package.json), then run `npm install`.
2. Run `npm run build`. For each patch the build reports, search
   `node_modules/vitessce/dist/` for the search string given below, check
   whether the bug is fixed upstream, and either update the snippet (with the
   new minified names) or remove the patch.
3. Check the patched behaviour in the browser, in both example views.

### Patch list

Each entry gives what the patch changes and why, whether it fixes a bug or adds
a feature, and a readable string to search for after an upgrade.
