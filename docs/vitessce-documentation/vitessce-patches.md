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
  list or `plugin.js` changes. This relies on Vite 7's
  `optimizeDeps.esbuildOptions`: when upgrading Vite, check that the dev server
  still applies the patches (a missing patch only makes the production build
  fail).

The `vitessce` package is minified, so snippets hold short names (for example
`Ua` or `Ha`) that change with each Vitessce release. Each entry in the patch
list below therefore gives a readable string to search for, which leads back to
the code after an upgrade.

A patch that needs more than a few words of code calls a function from
[helpers.js](../../frontend/patches/helpers.js) instead: the patch lists the
function names in `imports`, and the plugin imports them into each file the
patch changes. Helper names start with `clxpt` (`Clxpt` for components), because
they share that file's scope with Vitessce's own names. The dev server keeps the
helpers out of its Vitessce bundle and serves them as source like the other
frontend scripts, so editing `helpers.js` reloads the page (see
patchVitessceDeps() in [plugin.js](../../frontend/patches/plugin.js)).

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

#### Internals

- **view internals** (feature): exports the hooks and the title bar component
  that the Group Builder needs (`useLoaders`, `useMatchingLoader`,
  `useAsyncFunction`, `TitleInfo`), the coordination types of each view type
  that the tab view needs (`componentCoordinationTypes`), and the cell set hooks
  and helper that the cell type breakdown needs (`useObsSetsData`, `useReady`,
  `useUrls`, `mergeObsSets`), from Vitessce's main chunk, as the `vitessce`
  package does not export them. Plugins import them through the
  `clxpt-vitessce-internals` alias, which
  [vite.config.js](../../frontend/vite.config.js) points at that chunk by its
  file name: update `VITESSCE_CHUNK` after each upgrade (the chunk is the
  `index-*.js` file that `index.min.js` imports). The snippet is the chunk's
  final `export` statement; search for `Unrecognized URL Param Version` just
  above it. Importing from `@vitessce/*` packages instead would load a second
  copy of Vitessce, whose internals do not share state with the first.

#### Loading

- **queries never stale** (bug fix): Vitessce treated loaded data as stale at
  once, so a view shown later, such as the other plot of a tab view, loaded the
  data again and every view sharing it flashed its loading indicator, although
  nothing was downloaded. Loaded data is now kept for the whole visit, except
  data unused for 10 minutes, and failed loads are still retried. Search for
  `refetchOnWindowFocus` (the second match).

#### Display

- **dot plot height** (bug fix): the dot plot grows taller with each selected
  gene (20 pixels per gene) and its view scrolls, so circles no longer overlap
  when many genes are selected. Applies when genes are rows, Vitessce's default
  (`transpose: true`). Search for `Mean normalized`, just below the snippet.
  Scrolling comes from a CSS rule in `frontend/src/index.css`, since Vitessce
  hides overflow in its plot containers.
- **violin sample set colours** (bug fix): after a comparison is applied, the
  violin plot's legend and halves stayed grey until another redraw (for example
  a gene change), because its drawing effect did not depend on the sample set
  colours, which arrive after the selection. The effect now redraws when they
  arrive. Search for `Sample Group`, just above the snippet.
- **scatterplot set legend** (bug fix): a scatterplot (such as the UMAP)
  coloured by cell sets shows a legend of the selected sets, as the spatial view
  does. Vitessce gave the scatterplot's legend no set colours, so it showed no
  set legend at all. Search for `Contour percentile legend`, just below the
  snippet.
- **scatterplot legend extent** (bug fix): with several genes selected and the
  gene averaging set to one gene or to Difference, the scatterplot legend and
  its colour range slider read 0 to 1 whatever the values. The scatterplot
  combines the genes before measuring their range, so it has one range, but its
  legend looked that range up by gene position. The legend now gets that one
  range, as the spatial view's legend does. Point colours were already right.
  Search for `Contour percentile legend`, just below the snippet, which follows
  **scatterplot set legend**.
- **legend difference title** (bug fix): with the gene averaging set to
  Difference, legends were titled with the first gene only. They now read
  `<gene 1> - <gene 2>`. Search for `Mean of features`.
- **layer rows inline** (bug fix): since Vitessce 4.2.2, a layer controller row
  narrower than 450 pixels puts its opacity slider on a line of its own, which
  doubles the height of a Spatial Layers panel 3 grid columns wide. Rows now
  keep the slider beside the label down to 300 pixels. Narrower panels, such as
  2 grid columns, still wrap. Search for `@container (max-width:`.
- **layer header spacer** (bug fix): the empty cell after the image layer's
  visibility button, new in Vitessce 4.2.2, keeps at least 44 pixels, more than
  one column of a narrow panel. With **layer rows inline**, the row then
  overflows and the expand button wraps onto a line of its own. Without the
  minimum, the cell follows the 12-column grid, as in Vitessce 4.0. Search for
  `minWidth: "44px"`.
- **crosshair position** (bug fix): a cell hovered in another view (such as the
  UMAP) is marked in the spatial view by a crosshair, which was drawn below the
  cell, because the offset that stacks tooltips in the hovered view also moved
  it. The offset now applies only in the hovered view. Search for `Pixel Value`,
  just above the snippet.
- **lasso empty selections** (bug fix): a lasso in the spatial view ran on every
  visible segmentation channel, and each channel without cell locations (such as
  Nucleus) added an empty set to Cell Sets beside the real one. It now runs only
  on channels with locations, as long as any segmentation layer is shown, so it
  also works with only Nucleus visible. Search for `getObsSpotsQuadTree` (the
  first match), just above the snippet.
- **scale bar size** (bug fix): the spatial view's scale bar counted one image
  pixel as one micron, so its label was several times too large on Xenium. Its
  length now comes from the config's `clxptOptions.micronsPerUnit`, which the
  build reads from the store, and the bar is hidden when the config gives none.
  Uses `clxptMicronsPerUnit` in `helpers.js`, set by `App.jsx`. Search for
  `scalebar-layer` (the second match), inside the snippet.
- **scale bar colour** (feature): the scale bar is drawn black on a translucent
  white box instead of light grey, so it stays readable on light images such as
  H&E as well as dark ones. Uses `clxptScaleBarLayers` in `helpers.js`. Search
  for `layerName = "ScaleBarLayer"`, just below the snippet.
- **set colours** (feature): cells of the `Unassigned` set are drawn grey, and
  every other set takes the palette colour of its position in the config's
  `clxptOptions.setOrder`, which the build reads from the store (falling back to
  Vitessce's own position for sets not listed). This keeps each set's colour
  when samples present different sets. Uses `clxptSetColourIndex` in
  `helpers.js`, set by `App.jsx`. Search for
  `// Need to add one because its an array.`, just above the snippet.

#### Interaction

- **auto-fill** (feature): in the spatial view, cells are filled when they
  switch to gene colouring, which needs filled cells to be readable, and go back
  to outlines when they switch away (for example to cell sets). Ticking _Filled_
  by hand still works in between. Uses `useClxptAutoFill` in `helpers.js`.
  Search for `.SPATIAL_BETA]`: the snippet closes the segmentation channel
  coordination list just below.
- **gene chips** (feature): when several genes can be selected, the gene list
  shows a row of the selected genes between its search box and its table, each
  with a button that removes it, plus _Clear_, which deselects them all. The
  table shrinks to make room. Uses `ClxptGeneChips` and `clxptGeneChipsHeight`
  in `helpers.js`; three patches add the row (`gene chips`, search for
  `placeholder: "Search"`), shrink the table (`gene chips height`, search for
  `- 34 })] })`) and give _Clear_ the list's plain selection setter
  (`gene chips clear`, search for `featureListContainer, children`). The plain
  setter leaves the cells' colouring alone, whereas the list's own setter, used
  by each chip's button, also switches the colouring to genes.
- **set buttons** (feature): the Cell Sets toolbar gets _All_, which ticks every
  set of the hierarchy last ticked (or the first one), as clicking its name
  does, and _None_, which clears the selection, for which Vitessce has no
  gesture. Uses `ClxptSetButtons` in `helpers.js`; three patches add the buttons
  (`set buttons`, search for `.setOperationButtons, children:`), close the list
  of toolbar children they open (`set buttons end`, at the end of the same
  line), and pass the Cell Sets view's selection setter to its sets manager for
  _None_ (`set buttons setter`, search for `"cellSetSelection", draggable`).
