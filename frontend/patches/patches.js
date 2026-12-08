/**
 * Patches applied to Vitessce's dist code by plugin.js.
 *
 * Each `find` must occur exactly once across `vitessce` dist files. Minified
 * names in `find` change with each Vitessce version. Document each patch in
 * docs/vitessce-documentation/vitessce-patches.md, with readable string to
 * find it again after upgrade.
 */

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
]
