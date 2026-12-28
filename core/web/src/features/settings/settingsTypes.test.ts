import assert from "node:assert/strict";
import { test } from "node:test";
import { parseSection } from "./settingsTypes.ts";

test("an address names its settings section, old names included", () => {
  assert.equal(parseSection("backups"), "backups");
  assert.equal(parseSection("ai"), "ai-providers");
  assert.equal(parseSection("updates"), "general");
  assert.equal(parseSection("nothing-like-this"), "demo-data");
  assert.equal(parseSection(null), "demo-data");
});
