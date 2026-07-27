import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const distDir = join(import.meta.dirname, "..", "dist", "assets");

test("start_recording appears exactly once in the built bundle", { skip: !existsSync(distDir) ? "dist/ not built — run npm run build first" : false }, () => {
  const jsFile = readdirSync(distDir).find((f) => f.startsWith("index-") && f.endsWith(".js"));
  assert.ok(jsFile, "bundle exists");
  const code = readFileSync(join(distDir, jsFile), "utf-8");
  const count = (code.match(/start_recording/g) || []).length;
  assert.equal(count, 1, `expected 1 start_recording call, found ${count}`);
});
