import assert from "node:assert/strict";
import { test } from "node:test";
import { amendedTitle } from "./amendedTitle.ts";

test("amendedTitle prefixes Amended, then Further Amended, then keeps it", () => {
  assert.equal(amendedTitle("Response to Civil Claim"), "Amended Response to Civil Claim");
  assert.equal(amendedTitle("Amended Response to Civil Claim"), "Further Amended Response to Civil Claim");
  assert.equal(amendedTitle("Further Amended Notice"), "Further Amended Notice");
  assert.equal(amendedTitle(""), "");
});
