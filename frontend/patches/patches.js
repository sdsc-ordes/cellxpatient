/**
 * Patches applied to Vitessce's dist code by plugin.js.
 *
 * Each `find` must occur exactly once across `vitessce` dist files. Minified
 * names in `find` change with each Vitessce version. Document each patch in
 * docs/vitessce-documentation/vitessce-patches.md, with readable string to
 * find it again after upgrade.
 */

// Height of one gene row in dot plot, in pixels
const DOT_PLOT_ROW_HEIGHT = 20

export const PATCHES = [
  {
    // Internals for plugins (Ua useLoaders, jg useMatchingLoader, JD
    // useAsyncFunction, Ha TitleInfo), imported as "clxpt-vitessce-internals"
    name: "view internals",
    find: "export {\n  SUt as $,",
    replace:
      "export {\n  Ua as useLoaders, jg as useMatchingLoader, " +
      "JD as useAsyncFunction, Ha as TitleInfo,\n  SUt as $,",
  },
  {
    // Grow plot with gene count so circles do not overlap (C: plot data)
    name: "dot plot height",
    find: "T = n ? Xc(s - w - _ - 50, 10, 1 / 0) :",
    replace:
      "T = n ? Xc(s - w - _ - 50, Math.max(10, new Set(C.map((d) => d.keyFeature)).size * " +
      `${DOT_PLOT_ROW_HEIGHT}), 1 / 0) :`,
  },
  {
    // Redraw once sample set colours arrive instead of keeping fallback grey
    // (a: sampleSetSelection, w: isStratified, b: obsSetColorScale, l:
    // sampleSetColor)
    name: "violin sample set colours",
    find: '    a,\n    w,\n    b\n  ]), H("svg", { ref: E,',
    replace: '    a,\n    w,\n    b,\n    l\n  ]), H("svg", { ref: E,',
  },
  {
    // Give scatterplot legend set colours, as spatial view's legend has (F:
    // obsSetSelection, $: obsSetColor, Ec: expression extents)
    name: "scatterplot set legend",
    find: "    obsSetSelection: F,\n    extent: Ec,",
    replace: "    obsSetSelection: F,\n    obsSetColor: $,\n    extent: Ec,",
  },
]
