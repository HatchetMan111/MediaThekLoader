import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Absolute Basis ("/"): die App wird vom FastAPI-Backend unter "/" ausgeliefert
// und als PWA vom Root-Scope des Service Workers bedient. Dev-Proxy zeigt auf
// die FastAPI, damit `npm run dev` gegen echte Daten läuft.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8780",
    },
  },
});
