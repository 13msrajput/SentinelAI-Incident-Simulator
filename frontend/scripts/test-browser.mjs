import { spawnSync } from "node:child_process";
import { globSync } from "node:fs";
import { createRequire } from "node:module";
import { basename, join } from "node:path";
import process from "node:process";

const cli = createRequire(import.meta.url).resolve("@playwright/test/cli");
const args = process.argv.slice(2);
// Each suite starts a fresh provider fixture, SQLite database and real admission window.
// An explicit Playwright selection keeps its usual CLI semantics.
const suites = args.length
  ? [args]
  : globSync("tests/browser/**/*.spec.ts")
      .sort()
      .map((file) => [
        file.replaceAll("\\", "/"),
        "--output",
        join("test-results", basename(file, ".spec.ts")),
      ]);
if (suites.length === 0) throw new Error("No browser suites found");
for (const suite of suites) {
  const result = spawnSync(process.execPath, [cli, "test", ...suite], {
    stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}
