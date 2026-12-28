import assert from "node:assert/strict";
import { test } from "node:test";
import { money, signed } from "./money.ts";

test("amounts keep every digit that matters and at least two decimals", () => {
  assert.equal(money("1234567.5"), "1,234,567.50");
  assert.equal(money("50.0000"), "50.00");
  assert.equal(money("50.1250"), "50.125");
  assert.equal(money("999"), "999.00");
  assert.equal(money("12,50"), "12,50");
  assert.equal(money(""), "");
});

test("money out carries a minus sign", () => {
  assert.equal(signed("900", "debit"), "−900.00");
  assert.equal(signed("1120.00", "credit"), "1,120.00");
  assert.equal(signed("", "debit"), "");
});
