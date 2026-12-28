import assert from "node:assert/strict";
import { test } from "node:test";
import { focusableItems, focusWhenShown, openFocusForKey, openPopup } from "./menuKeys.ts";

test("Enter, Space and ArrowDown open on the first entry; ArrowUp on the last; other keys do nothing", () => {
  assert.equal(openFocusForKey("Enter"), "first");
  assert.equal(openFocusForKey(" "), "first");
  assert.equal(openFocusForKey("ArrowDown"), "first");
  assert.equal(openFocusForKey("ArrowUp"), "last");
  for (const key of ["Tab", "Escape", "a", "ArrowLeft"]) assert.equal(openFocusForKey(key), null);
});

/** Just enough DOM for the helpers: items with aria-disabled and a focus() that records itself. */
function fakeMenu(names: [string, boolean][]) {
  const focused: string[] = [];
  const el = (name: string, disabled = false) => ({
    name, focus: () => focused.push(name), getAttribute: (a: string) => (a === "aria-disabled" && disabled ? "true" : null),
  });
  const items = names.map(([n, d]) => el(n, d));
  const menu = el("menu");
  const root = {
    querySelectorAll: (sel: string) => (sel === '[role="menuitem"]' ? items : []),
    querySelector: (sel: string) => (sel === '[role="menu"]' ? menu : null),
  } as unknown as ParentNode;
  return { root, focused };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 120));

test("disabled entries are skipped; the first or last usable one gets focus once the menu appears", async () => {
  const { root, focused } = fakeMenu([["New edition", true], ["Private log", false], ["Record sent", false], ["Gone", true]]);
  assert.deepEqual(focusableItems(root).map((e) => (e as unknown as { name: string }).name), ["Private log", "Record sent"]);
  let shown = false;
  focusWhenShown(() => (shown ? root : null), "first", 25, 5);
  setTimeout(() => { shown = true; }, 20); // the popup arrives a little after the key press
  await settle();
  assert.deepEqual(focused, ["Private log"]);
  focusWhenShown(() => root, "last", 25, 5);
  await settle();
  assert.deepEqual(focused, ["Private log", "Record sent"]);
});

test("a menu whose entries are all disabled gets focus itself; a cancelled open focuses nothing", async () => {
  const { root, focused } = fakeMenu([["A", true], ["B", true]]);
  focusWhenShown(() => root, "first", 25, 5);
  await settle();
  assert.deepEqual(focused, ["menu"]);
  const other = fakeMenu([["C", false]]);
  let shown = false;
  const cancel = focusWhenShown(() => (shown ? other.root : null), "first", 25, 5);
  cancel();
  shown = true;
  await settle();
  assert.deepEqual(other.focused, []);
});

test("the newest open popup is the one that gets the keyboard; none open gives nothing", () => {
  const asked: string[] = [];
  const page = (found: string[]) => ({ querySelectorAll: (sel: string) => { asked.push(sel); return found; } }) as unknown as ParentNode;
  assert.equal(openPopup(page(["closing", "new"]), "cm-popup"), "new");
  assert.equal(openPopup(page([]), "cm-popup"), null);
  assert.equal(asked[0], ".cm-popup:not(.ant-dropdown-hidden)");
});
