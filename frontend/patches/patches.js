/**
 * Patches applied to Vitessce's dist code by plugin.js.
 *
 * Each `find` must occur exactly once across @vitessce/all and @vitessce/vit-s
 * dist files. Avoid bundler-added suffixes (`clamp$9`, `data2`) in `find`:
 * they can shift between releases. Document each patch in
 * docs/vitessce_documentation/vitessce_patches.md.
 */

export const PATCHES = []
