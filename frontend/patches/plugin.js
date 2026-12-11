/**
 * Build-time patches of Vitessce's prebuilt code.
 *
 * Each patch in patches.js replaces one exact snippet of `vitessce` dist code
 * as it is read. Dist code is minified, so snippets hold names specific to
 * one Vitessce version. Build fails when snippet matches more than once or
 * patch matches nowhere, so upgrade cannot silently drop patch
 * (docs/vitessce-documentation/vitessce-patches.md lists patches and upgrade
 * steps).
 *
 * Patch can call functions of helpers.js: names listed in its `imports` are
 * imported into each file it changes, so replacement stays short.
 *
 * Vite plugins do not run on dependencies that dev server pre-bundles with
 * esbuild, so same patches are applied there through esbuild plugin. Relies
 * on optimizeDeps.esbuildOptions (Vite 7): recheck if Vite changes optimiser.
 */

import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { readFile } from "node:fs/promises"
import { fileURLToPath } from "node:url"
import { normalizePath } from "vite"
import { PATCHES } from "./patches.js"

const TARGET = /[\\/]node_modules[\\/]vitessce[\\/]dist[\\/][^\\/]+\.js$/

const HELPERS = fileURLToPath(new URL("./helpers.js", import.meta.url))

// Changes with patch list, so dev server re-bundles dependencies on edit.
// Helpers stay out of pre-bundle (see patchVitessceDeps); if they are ever
// bundled again, hash them here too
const PATCHES_HASH = createHash("sha256")
  .update(JSON.stringify(PATCHES))
  .update(readFileSync(fileURLToPath(import.meta.url)))
  .digest("hex")
  .slice(0, 8)

/**
 * Apply every patch whose snippet occurs in one Vitessce file, importing
 * helpers those patches call.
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
  const imports = new Set()
  for (const patch of PATCHES) {
    const count = patched.split(patch.find).length - 1
    if (count === 0) continue
    if (count > 1 || applied.has(patch.name)) {
      throw new Error(`Vitessce patch '${patch.name}' matches more than once`)
    }
    patched = patched.replace(patch.find, () => patch.replace)
    applied.add(patch.name)
    for (const name of patch.imports ?? []) imports.add(name)
  }
  if (patched === code) return null
  if (!imports.size) return patched
  const names = [...imports].join(", ")
  return `import { ${names} } from ${JSON.stringify(HELPERS)};\n${patched}`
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
 * Vite plugins patching Vitessce in `vite build`, and reloading dev page
 * when helpers change.
 *
 * Dev server pre-bundles Vitessce once, importing helpers as source (see
 * patchVitessceDeps). Fast Refresh after helper edit would re-run app code
 * against cached Vitessce, still holding old helpers, so page reloads.
 *
 * Returns:
 * --------
 * plugins: object[]
 *   Vite plugins.
 */
export function patchVitessce() {
  const applied = new Set()
  const helpers = normalizePath(HELPERS)
  return [
    {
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
    },
    {
      name: "patch-vitessce-reload-helpers",
      apply: "serve",
      hotUpdate({ file }) {
        if (normalizePath(file) !== helpers) return
        this.environment.hot.send({ type: "full-reload" })
        return []
      },
    },
  ]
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
      // Leave helpers out of pre-bundle: dev server serves them as source,
      // so editing them reloads page (see patchVitessce) instead of needing restart
      build.onResolve({ filter: /[\\/]helpers\.js$/ }, (args) => {
        if (args.path !== HELPERS) return undefined
        const path = `/@fs/${normalizePath(HELPERS).replace(/^\//, "")}`
        return { path, external: true }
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
