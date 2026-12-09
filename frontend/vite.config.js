import react from "@vitejs/plugin-react"
import { fileURLToPath } from "node:url"
import { defineConfig } from "vite"
import { patchVitessce, patchVitessceDeps } from "./patches/plugin.js"

// Chunk holding Vitessce's internals, same module as "vitessce" imports so
// one store and one React context. File name changes with Vitessce version
const VITESSCE_CHUNK = fileURLToPath(
  new URL("./node_modules/vitessce/dist/index-BL5KKRfQ.js", import.meta.url),
)

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), patchVitessce()],
  resolve: { alias: { "clxpt-vitessce-internals": VITESSCE_CHUNK } },
  optimizeDeps: {
    esbuildOptions: { plugins: [patchVitessceDeps()] },
  },
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8008",
        changeOrigin: true,
      },
      "/data": {
        target: "http://127.0.0.1:8008",
        changeOrigin: true,
      },
    },
  },
})
