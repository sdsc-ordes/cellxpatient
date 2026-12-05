## Vitessce build patches

The frontend renders Vitessce from `@vitessce/all` and `@vitessce/vit-s`. Custom
views, such as the Group Builder, are added as plugins. Changes to Vitessce's
own views (bug fixes and behaviour that plugins cannot reach) are made by
patches applied when the frontend is built.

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

`@vitessce/all` and `@vitessce/vit-s` are distributed with readable names (for
example `nextCellSetColor`), unlike the minified `vitessce` package, so a
snippet only stops matching when Vitessce changes that code. Snippets should
avoid the suffixes the bundler adds to resolve name clashes (`clamp$9`,
`data2`), as these can shift between releases.

The build stops with an error when a snippet matches more than once
(`Vitessce patch '<name>' matches more than once`) or matches nowhere
(`Vitessce patches not applied: <names>`), so an upgrade cannot silently drop a
patch.

### Upgrading Vitessce

1. Update the exact versions of `@vitessce/all`, `@vitessce/vit-s` and
   `@vitessce/constants` in [package.json](../../frontend/package.json)
   together, then run `npm install`.
2. Run `npm run build`. For each patch the build reports, search
   `node_modules/@vitessce/all/dist/` (or `@vitessce/vit-s/dist/`) for the
   search string given below, check whether the bug is fixed upstream, and
   either update the snippet or remove the patch.
3. Check the patched behaviour in the browser, in both example views.

### Patch list

Each entry gives what the patch changes and why, whether it fixes a bug or adds
a feature, and a readable string to search for after an upgrade.

#### Display

- **dot plot height** (bug fix): the dot plot grows taller with each selected
  gene (20 pixels per gene) and its view scrolls, so circles no longer overlap
  when many genes are selected. Applies when genes are rows, Vitessce's default
  (`transpose: true`). Search for `autoMarginForSampleSet - 50`.
- **violin sample set colours** (bug fix): after a comparison is applied, the
  violin plot's legend and halves stayed grey until another redraw (for example
  a gene change), because its drawing effect did not depend on the sample set
  colours, which arrive after the selection. The effect now redraws when they
  arrive. Search for `obsSetColorScale` in `CellSetExpressionPlot`.
