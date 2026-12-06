import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Dev: /api is proxied to the FastAPI server, so the browser sees one origin (no CORS).
// Production: serve dist/ behind the same reverse proxy as the API.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000" },
    // Tests read two backend files as text (?raw) to check the legal pages against the code's
    // defaults (src/test/legal.test.tsx). Allowed only in Vitest ("test" mode), so the dev
    // server never serves backend files. A folder, not the two files: Vite compares the id
    // with its "?raw" query, which never equals a file entry (only cached transforms passed).
    // Relative paths resolve against this folder; .env is outside ../backend and on Vite's deny list.
    fs: mode === "test" ? { allow: [".", "../backend"] } : undefined,
  },
  test: {
    environment: "jsdom",
    globals: true,
  },
}));
