/**
 * Build-time patches of Vitessce's prebuilt code.
 *
 * Each patch in patches.js replaces one exact snippet of @vitessce/all or
 * @vitessce/vit-s dist code as it is read. Their dist code keeps readable
 * names, so snippets survive upgrades unless Vitessce edits that code. Build
 * fails when snippet matches more than once or patch matches nowhere, so
 * upgrade cannot silently drop patch (docs/vitessce_documentation/
 * vitessce_patches.md lists patches and upgrade steps).
 *
 * Vite plugins do not run on dependencies that dev server pre-bundles with
 * esbuild, so same patches are applied there through esbuild plugin. Relies
 * on optimizeDeps.esbuildOptions (Vite 7): recheck if Vite changes optimiser.
 */

import { createHash } from "node:crypto"
import { readFile } from "node:fs/promises"
import { PATCHES } from "./patches.js"

const TARGET =
  /[\\/]node_modules[\\/]@vitessce[\\/](all|vit-s)[\\/]dist[\\/][^\\/]+\.js$/

// Changes with patch list, so dev server re-bundles dependencies on edit
const PATCHES_HASH = createHash("sha256")
  .update(JSON.stringify(PATCHES))
  .digest("hex")
  .slice(0, 8)

/**
 * Apply every patch whose snippet occurs in one Vitessce file.
 *
 * Parameters:
 * -----------
 * code: string
 *   File content.
 * applied: Set<string>
 *   Names of patches already applied in this build; updated in place.
 *
 * Returns:
 * --------
 * patched: string | null
 *   Patched content, or null when no patch matched.
 */
function applyPatches(code, applied) {
  let patched = code
  for (const patch of PATCHES) {
    const count = patched.split(patch.find).length - 1
    if (count === 0) continue
    if (count > 1 || applied.has(patch.name)) {
      throw new Error(`Vitessce patch '${patch.name}' matches more than once`)
    }
    patched = patched.replace(patch.find, () => patch.replace)
    applied.add(patch.name)
  }
  return patched === code ? null : patched
}

/**
 * Throw when some patches matched no Vitessce file.
 *
 * Parameters:
 * -----------
 * applied: Set<string>
 *   Names of patches applied in this build.
 */
function checkAllApplied(applied) {
  const missing = PATCHES.filter((patch) => !applied.has(patch.name))
  if (missing.length) {
    const names = missing.map((patch) => patch.name).join(", ")
    throw new Error(`Vitessce patches not applied: ${names}`)
  }
}

/**
 * Vite plugin patching Vitessce in `vite build`.
 *
 * Returns:
 * --------
 * plugin: object
 *   Vite plugin.
 */
export function patchVitessce() {
  const applied = new Set()
  return {
    name: "patch-vitessce",
    enforce: "pre",
    apply: "build",
    transform(code, id) {
      if (!TARGET.test(id.split("?")[0])) return null
      const patched = applyPatches(code, applied)
      return patched === null ? null : { code: patched, map: null }
    },
    buildEnd(error) {
      if (!error) checkAllApplied(applied)
    },
  }
}

/**
 * esbuild plugin patching Vitessce while dev server pre-bundles dependencies.
 *
 * Returns:
 * --------
 * plugin: object
 *   esbuild plugin, for optimizeDeps.esbuildOptions.plugins.
 */
export function patchVitessceDeps() {
  return {
    name: `patch-vitessce-${PATCHES_HASH}`,
    setup(build) {
      const applied = new Set()
      let loadedVitessce = false
      build.onStart(() => {
        applied.clear()
        loadedVitessce = false
      })
      build.onLoad({ filter: TARGET }, async (args) => {
        loadedVitessce = true
        const patched = applyPatches(await readFile(args.path, "utf8"), applied)
        return patched === null
          ? undefined
          : { contents: patched, loader: "js" }
      })
      // Dependency scan and partial re-bundles never load Vitessce
      build.onEnd((result) => {
        if (loadedVitessce && !result.errors.length) checkAllApplied(applied)
      })
    },
  }
}
