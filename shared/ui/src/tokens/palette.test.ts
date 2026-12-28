import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { contrast, PALETTE, type Mode, type Role } from "./palette.ts";

const css = readFileSync(new URL("./tokens.css", import.meta.url), "utf8");
const MODES: Mode[] = ["light", "dark"];

/** The variables of one theme's rule in tokens.css. */
function declared(mode: Mode): Record<string, string> {
  const start = css.indexOf(mode === "light" ? ":root {" : ':root[data-theme="dark"] {');
  assert.ok(start >= 0, `tokens.css has a ${mode} rule`);
  const body = css.slice(start, css.indexOf("\n}", start));
  return Object.fromEntries([...body.matchAll(/--c-([a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

test("the stylesheet and Ant Design get the same colours", () => {
  for (const mode of MODES) {
    const vars = declared(mode);
    for (const [role, value] of Object.entries(PALETTE[mode])) assert.equal(vars[role], value, `${mode} --c-${role}`);
  }
});

function atLeast(ratio: number, mode: Mode, fg: Role[], bg: Role[]) {
  for (const f of fg) for (const b of bg) {
    const got = contrast(PALETTE[mode][f], PALETTE[mode][b]);
    assert.ok(got >= ratio, `${mode}: ${f} on ${b} is ${got.toFixed(2)}:1, needs ${ratio}:1`);
  }
}

test("text reads on every surface it sits on (WCAG AA, 4.5:1)", () => {
  for (const mode of MODES) {
    atLeast(4.5, mode, ["text", "text-2", "link"], ["side", "centre", "raised", "paper", "ground", "hover", "active", "selected", "row-hover"]);
    atLeast(4.5, mode, ["text-3"], ["side", "centre", "raised", "paper", "ground", "hover", "selected", "row-hover"]);
    atLeast(4.5, mode, ["link"], ["accent-soft"]);
    atLeast(4.5, mode, ["on-accent"], ["accent"]);
    atLeast(4.5, mode, [mode === "dark" ? "centre" : "on-accent"], ["error"]); // red buttons (dangerColor in shell/theme.ts)
    atLeast(4.5, mode, ["ok", "warn", "error", "info", "privileged", "supports", "contradicts", "ai"], ["centre", "raised", "paper", "selected"]);
    for (const s of ["ok", "warn", "error", "info", "privileged", "contradicts", "ai"] as const) atLeast(4.5, mode, [s], [`${s}-bg`]);
  }
});

test("focus rings and field outlines stand out (WCAG 1.4.11, 3:1)", () => {
  for (const mode of MODES) {
    atLeast(3, mode, ["focus"], ["side", "centre", "raised", "paper", "hover", "selected"]);
    atLeast(3, mode, ["line-ctl"], ["centre", "raised", "paper"]);
    atLeast(3, mode, ["accent"], ["centre", "side"]);
  }
});

/** Hue in degrees, 0 to 360. */
function hue(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b);
  const h = max === r ? (g - b) / d : max === g ? 2 + (b - r) / d : 4 + (r - g) / d;
  return (h * 60 + 360) % 360;
}

test("AI has a colour of its own, not one that says what evidence does", () => {
  for (const mode of MODES) for (const other of ["contradicts", "supports", "accent", "error", "warn", "privileged"] as const) {
    const gap = Math.abs(hue(PALETTE[mode].ai) - hue(PALETTE[mode][other]));
    assert.ok(Math.min(gap, 360 - gap) >= 25, `${mode}: ai is ${Math.round(gap)} degrees from ${other}`);
  }
});
