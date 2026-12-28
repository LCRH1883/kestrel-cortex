import assert from "node:assert/strict";
import test from "node:test";
import { templateParts, templateWhere } from "./templateWords.ts";

test("filled-in parts read as words", () => {
  assert.deepEqual(templateParts("Dear {{recipient_name}},\n{{ house_no }}"), [
    { text: "Dear ", fills: false }, { text: "Recipient", fills: true }, { text: ",\n", fills: false }, { text: "house no", fills: true },
  ]);
  assert.deepEqual(templateParts("Plain"), [{ text: "Plain", fills: false }]);
});

test("a template says who it is for and where it can be used", () => {
  const t = { audience_label: "Witness", is_system: false, scope: "global" as const };
  assert.equal(templateWhere(t), "Witness · all cases");
  assert.equal(templateWhere({ ...t, scope: "case" }), "Witness · this case");
  assert.equal(templateWhere({ ...t, is_system: true }), "Witness · built-in");
});
