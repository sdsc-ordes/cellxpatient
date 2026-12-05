import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"
import { patchVitessce, patchVitessceDeps } from "./patches/plugin.js"

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), patchVitessce()],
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
