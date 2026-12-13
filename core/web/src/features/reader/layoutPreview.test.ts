import assert from "node:assert/strict";
import test from "node:test";
import type { Word } from "@caseorg/viewers/pdf/types";
import { previewLayout } from "./layoutPreview.ts";

type Cell = [x: number, text: string];

function page(rows: Cell[][]) {
  const words: Word[] = [];
  let text = "";
  let offset = 0;
  function append(value: string) {
    text += value;
    offset += Array.from(value).length;
  }
  rows.forEach((row, line) => {
    if (line) append("\n");
    const top = (line + 1) / 20;
    row.forEach(([left, contents], col) => {
      contents.split(" ").forEach((word, i) => {
        if (i || col) append(" ");
        const start = offset;
        append(word);
        const x = left + i / 20;
        words.push([start, offset, x, top, x + 0.04, top + 0.03]);
      });
    });
  });
  return { text, words };
}

const bilingual: Cell[][] = [
  [[0.10, "First paragraph"], [0.58, "처리 방법"]],
  [[0.10, "Deposit CAD 210.00"], [0.58, "납품 완료"]],
  [[0.10, "Return by Friday"], [0.58, "다음 작업 🙂"]],
];

test("column preview changes order without losing headings, repeated words, numeric values or Unicode", () => {
  const heading: Cell[] = [[0.42, "Synthetic 🙂 header"]];
  const footer: Cell[] = [[0.20, "Synthetic footer"]];
  const { text, words } = page([heading, ...bilingual, footer]);
  const result = previewLayout(text, words);
  assert.equal(result.status, "candidate");
  if (result.status !== "candidate") assert.fail("No layout candidate");
  assert.equal(result.text, [
    "Synthetic 🙂 header",
    "First paragraph",
    "Deposit CAD 210.00",
    "Return by Friday",
    "",
    "처리 방법",
    "납품 완료",
    "다음 작업 🙂",
    "Synthetic footer",
  ].join("\n"));
  assert.deepEqual(result.text.split(/\s+/u).sort(), text.split(/\s+/u).sort());
  const [left, right] = result.columns;
  assert.deepEqual([left[0], left[1], right[0], right[1]], [0.10, 0.10, 0.58, 0.10]);
  assert.equal(left[3], right[3]);
  assert.ok(left[2] < right[0]);
});

test("ordinary text and separate paired bands do not produce a rearranged page", () => {
  const single = page(bilingual.map((line) => [line[0]]));
  assert.deepEqual(previewLayout(single.text, single.words), { status: "unclear" });
  const mixed = page([...bilingual, [[0.42, "A separating heading"]], ...bilingual]);
  assert.deepEqual(previewLayout(mixed.text, mixed.words), { status: "unclear" });
  const grid = page([
    [[0.10, "201 CAD"], [0.54, "142 145"]],
    [[0.10, "456 CAD"], [0.54, "231 211"]],
    [[0.10, "678 CAD"], [0.54, "883 765"]],
  ]);
  assert.deepEqual(previewLayout(grid.text, grid.words), { status: "unclear" });
});

test("sparse, garbled or incomplete geometry does not produce a suggestion", () => {
  assert.deepEqual(previewLayout("Scanned page", null), { status: "sparse" });
  const { text, words } = page(bilingual);
  assert.deepEqual(previewLayout(`\uFFFD ${text}`, words), { status: "sparse" });
  assert.deepEqual(previewLayout(text, words.slice(1)), { status: "geometry" });
  words[0][2] = -0.1;
  assert.deepEqual(previewLayout(text, words), { status: "geometry" });
});

test("oversized pages are not analyzed", () => {
  assert.deepEqual(previewLayout("word ".repeat(10_000), null), { status: "complex" });
});
