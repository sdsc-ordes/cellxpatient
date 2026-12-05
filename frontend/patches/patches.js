/**
 * Patches applied to Vitessce's dist code by plugin.js.
 *
 * Each `find` must occur exactly once across @vitessce/all and @vitessce/vit-s
 * dist files. Avoid bundler-added suffixes (`clamp$9`, `data2`) in `find`:
 * they can shift between releases. Document each patch in
 * docs/vitessce_documentation/vitessce_patches.md.
 */

// Height of one gene row in dot plot, in pixels
const DOT_PLOT_ROW_HEIGHT = 20

export const PATCHES = [
  {
    // Grow plot with gene count so circles do not overlap
    name: "dot plot height",
    find: "autoMarginForSampleSet - 50, 10, Infinity)",
    replace:
      "autoMarginForSampleSet - 50, Math.max(10, new Set(rawData.map((d) => d.featureKey + d.feature)).size * " +
      `${DOT_PLOT_ROW_HEIGHT}), Infinity)`,
  },
  {
    // Redraw once sample set colours arrive instead of keeping fallback grey
    name: "violin sample set colours",
    find: "    isStratified,\n    obsSetColorScale\n  ]);",
    replace:
      "    isStratified,\n    obsSetColorScale,\n    sampleSetColor\n  ]);",
  },
]
