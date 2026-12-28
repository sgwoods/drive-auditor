// @ts-expect-error Node's types aren't installed, and only this line needs them.
import { execSync } from "node:child_process";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/** 0.1.<number of commits>, so everyone with the same code sees the same number. */
function version(): string {
  try {
    const commits = String(execSync("git rev-list --count HEAD", { stdio: ["ignore", "pipe", "ignore"] })).trim();
    return `0.1.${commits.padStart(3, "0")}`;
  } catch {
    return "0.1.000";
  }
}
const build = JSON.stringify({ version: version(), built: new Date().toISOString() });

export default defineConfig({
  define: { __BUILD__: build },
  plugins: [react(), tailwindcss(), {
    name: "build-info",
    generateBundle() { this.emitFile({ type: "asset", fileName: "build.json", source: build }); },
  }],
  build: { outDir: "../backend/static", emptyOutDir: true },
  server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy: { "/api": "http://127.0.0.1:8765" } },
});
