import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// Guard against absolute API URLs in app code. Requests must go through API_BASE
// (relative by default) so the nginx /api/ proxy, the Vite dev proxy and
// VITE_API_URL all apply. A hardcoded http://localhost:8000 only works when the
// browser runs on the same machine as the API.
const SRC_DIR = join(__dirname, "..", "..");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      return name === "__tests__" || name === "test" ? [] : sourceFiles(path);
    }
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe("API base URL", () => {
  it("app code never hardcodes the backend host", () => {
    const offenders = sourceFiles(SRC_DIR).filter((file) =>
      /https?:\/\/(localhost|127\.0\.0\.1):8000/.test(readFileSync(file, "utf8"))
    );
    expect(offenders.map((file) => relative(SRC_DIR, file))).toEqual([]);
  });
});
