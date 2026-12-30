// @ts-expect-error Node's types aren't installed, and only this line needs them.
import { execSync } from "node:child_process";
// @ts-expect-error Same here.
import { readFileSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/** The series, then the number of commits since it began, so everyone with the same code sees the same number. */
function version(): string {
  const { series, commits_before, label } = JSON.parse(readFileSync("../tools/version.json", "utf8"));
  const named = (number: number) => [`${series}.${String(number).padStart(3, "0")}`, label].filter(Boolean).join(" ");
  try {
    return named(Number(String(execSync("git rev-list --count HEAD", { stdio: ["ignore", "pipe", "ignore"] })).trim()) - commits_before);
  } catch {
    return named(0);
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
